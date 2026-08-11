"""
The model transport — one seam, three vendors, hardened, accounted, **replayable**.

Position in the trust model: *below the lattice*, exactly like every other
formaliser (ARCHITECTURE §8, §1.1 principle 1). Nothing in this module can emit a
verdict; it emits `ModelReply`, which is text and metadata. The reason it exists
as its own module rather than three copies of `urllib` is that every model-facing
capability in VERITAS needs the same four properties, and getting them right once
is cheaper than getting them wrong five times. `providers.py` holds the per-vendor
wire formats; everything below is identical whichever vendor answers, which is
the property that makes the vendor swappable:

1. **Every failure is an abstention.** No network, no key, 429, malformed JSON,
   truncated output, schema violation — all of them return a `ModelReply` with
   `error` set. There is no code path from a model failure to an exception in a
   caller, because a verification tool that crashes when a model is down has made
   the model load-bearing, which is the one thing this architecture forbids.

2. **Every call is content-addressed and replayable.** A `Cassette` records
   `request_hash -> reply` to a JSON file. `VERITAS_MODEL_CASSETTE_LEGACY=path` replays
   it. This is not a test fixture: it is the same idea as `ReplayBundle`
   (§10) applied to the untrusted plane. A reviewer with the cassette can replay
   *our exact model outputs* on their hardware, offline, and re-derive every
   verdict — so "the demo depends on a live API" stops being true, and an
   evidence pack can carry the model calls that produced it.

3. **Every call is metered.** `UsageLedger` accumulates prompt/candidate tokens
   and wall time. That number feeds the economics module: the flywheel claim
   ("verification gets cheaper the more you verify") is only worth making if the
   cost curve is *measured*, and this is where the measurement comes from.

4. **Structured output is enforced twice.** We ask the vendor for
   `responseMimeType: application/json` with a `responseSchema`, and then we
   validate the parse ourselves anyway. Trusting a model to honour its own
   schema is trusting a model.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from .providers import (  # noqa: F401  (re-exported for callers)
    PROVIDERS,
    Capabilities,
    Provider,
    UnsupportedPart,
    capability_matrix,
    get_provider,
    resolve_provider,
)
from .providers import _PRICES as PRICE_USD_PER_MTOK

DEFAULT_MODEL = "gemini-2.5-flash"
DEFAULT_PRO_MODEL = "gemini-2.5-pro"
BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"


@dataclass(frozen=True)
class Part:
    """One piece of a multimodal prompt.

    `text` for prose; `inline_data` for a PDF page, a photograph of a whiteboard,
    a scanned drawing. The distinction matters because the *provenance* of a
    candidate extracted from an image is different from one extracted from
    Markdown, and the difference has to survive into the certificate.
    """

    text: Optional[str] = None
    mime_type: str = ""
    data_b64: str = ""

    def to_api(self) -> Dict[str, Any]:
        if self.text is not None:
            return {"text": self.text}
        return {"inlineData": {"mimeType": self.mime_type, "data": self.data_b64}}

    def digest_material(self) -> str:
        if self.text is not None:
            return "t:" + self.text
        return f"b:{self.mime_type}:{hashlib.sha256(self.data_b64.encode()).hexdigest()}"


@dataclass
class Usage:
    prompt_tokens: int = 0
    candidate_tokens: int = 0
    thought_tokens: int = 0
    calls: int = 0
    wall_ms: float = 0.0
    cache_hits: int = 0

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.candidate_tokens + self.thought_tokens

    def estimated_usd(self, model: str = DEFAULT_MODEL) -> float:
        """An *estimate*, from a published price table that can go stale."""
        pin, pout = PRICE_USD_PER_MTOK.get(model, PRICE_USD_PER_MTOK[DEFAULT_MODEL])
        return (self.prompt_tokens * pin + (self.candidate_tokens + self.thought_tokens) * pout) / 1e6

    # `Usage` is vendor-neutral: `candidate_tokens` is Google's name for what
    # OpenAI calls completion tokens and Anthropic calls output tokens. The
    # providers normalise into these three fields so accounting, pricing and the
    # economics module do not have to know which vendor answered.

    def as_dict(self, model: str = DEFAULT_MODEL) -> Dict[str, Any]:
        return {
            "calls": self.calls,
            "cache_hits": self.cache_hits,
            "prompt_tokens": self.prompt_tokens,
            "candidate_tokens": self.candidate_tokens,
            "thought_tokens": self.thought_tokens,
            "total_tokens": self.total_tokens,
            "wall_ms": round(self.wall_ms, 1),
            "estimated_usd": round(self.estimated_usd(model), 6),
            "estimate_basis": "published list price; may be stale; no decision depends on it",
        }


@dataclass
class UsageLedger:
    """Process-wide accounting, per model. Additive, never resets silently."""

    per_model: Dict[str, Usage] = field(default_factory=dict)

    def record(self, model: str, **kw: Any) -> None:
        u = self.per_model.setdefault(model, Usage())
        for k, v in kw.items():
            setattr(u, k, getattr(u, k) + v)

    @property
    def total(self) -> Usage:
        t = Usage()
        for u in self.per_model.values():
            t.prompt_tokens += u.prompt_tokens
            t.candidate_tokens += u.candidate_tokens
            t.thought_tokens += u.thought_tokens
            t.calls += u.calls
            t.wall_ms += u.wall_ms
            t.cache_hits += u.cache_hits
        return t

    def as_dict(self) -> Dict[str, Any]:
        return {
            "per_model": {m: u.as_dict(m) for m, u in sorted(self.per_model.items())},
            "total_calls": self.total.calls,
            "total_tokens": self.total.total_tokens,
            "estimated_usd": round(sum(u.estimated_usd(m) for m, u in self.per_model.items()), 6),
        }


@dataclass
class ModelReply:
    """A model reply, or an abstention. Never a verdict."""

    text: str = ""
    error: str = ""
    model: str = DEFAULT_MODEL
    request_hash: str = ""
    usage: Usage = field(default_factory=Usage)
    finish_reason: str = ""
    replayed: bool = False

    @property
    def ok(self) -> bool:
        return not self.error and bool(self.text)

    def json(self) -> Optional[Any]:
        """Parse the reply as JSON, or return None. Never raises.

        Models fence JSON in backticks even when told not to and even when the
        API is in JSON mode, so the fence is stripped defensively. A parse
        failure is an abstention, not an exception.
        """
        raw = self.text.strip()
        if raw.startswith("```"):
            raw = raw.strip("`")
            if raw.lower().startswith("json"):
                raw = raw[4:]
        try:
            return json.loads(raw.strip())
        except Exception:
            return None


class Cassette:
    """Content-addressed record/replay of model calls.

    The point is not test speed. It is that a `Cassette` makes an *untrusted*
    input reproducible: ship it beside a certificate and a third party can
    re-derive every verdict on their own hardware with no API key, no network,
    and no trust in us — which is the whole argument of this project applied to
    the one component that is genuinely non-deterministic.
    """

    def __init__(self, path: Optional[str | Path] = None, mode: str = "auto") -> None:
        self.path = Path(path) if path else None
        self.mode = mode  # "auto" | "replay" | "record" | "off"
        self.entries: Dict[str, Dict[str, Any]] = {}
        self.misses: List[str] = []
        if self.path and self.path.exists():
            try:
                self.entries = json.loads(self.path.read_text(encoding="utf-8"))
            except Exception:
                self.entries = {}

    def get(self, key: str) -> Optional[ModelReply]:
        e = self.entries.get(key)
        if e is None:
            self.misses.append(key)
            return None
        u = e.get("usage", {})
        return ModelReply(
            text=e.get("text", ""),
            error=e.get("error", ""),
            model=e.get("model", DEFAULT_MODEL),
            request_hash=key,
            finish_reason=e.get("finish_reason", ""),
            replayed=True,
            usage=Usage(
                prompt_tokens=u.get("prompt_tokens", 0),
                candidate_tokens=u.get("candidate_tokens", 0),
                thought_tokens=u.get("thought_tokens", 0),
                calls=1,
                cache_hits=1,
            ),
        )

    def put(self, key: str, reply: ModelReply) -> None:
        self.entries[key] = {
            "text": reply.text,
            "error": reply.error,
            "model": reply.model,
            "finish_reason": reply.finish_reason,
            "usage": {
                "prompt_tokens": reply.usage.prompt_tokens,
                "candidate_tokens": reply.usage.candidate_tokens,
                "thought_tokens": reply.usage.thought_tokens,
            },
        }

    def save(self) -> None:
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.entries, indent=2, sort_keys=True), encoding="utf-8")

    def digest(self) -> str:
        """A hash over the whole cassette — goes in the evidence pack."""
        blob = json.dumps(self.entries, sort_keys=True).encode()
        return "b3:" + hashlib.sha256(blob).hexdigest()[:32]


@dataclass
class ModelConfig:
    """Request settings, plus which vendor answers them.

    `provider` defaults to `None`, meaning *resolve at construction*: an explicit
    `VERITAS_MODEL_PROVIDER`, else the first vendor whose key is present. `model`
    likewise defaults to that provider's default rather than to any one vendor's model
    id, so selecting a provider does not also require knowing its catalogue.
    """

    model: str = ""
    provider: Optional[str] = None
    api_key_env: str = ""
    base_url: str = ""
    timeout_s: float = 45.0
    max_retries: int = 3
    backoff_s: float = 0.75
    #: `thinking_budget=0` disables reasoning tokens; -1 lets the model decide.
    #: Set per task: extraction wants 0 (cheap, mechanical), repair wants budget
    #: (it is search), narration wants 0 (it must not reason its way to a number).
    thinking_budget: Optional[int] = None
    temperature: float = 0.0
    max_output_tokens: int = 8192


class ModelClient:
    """The only place in VERITAS that talks to a model vendor.

    One seam, three wire formats. The class keeps its name for the callers that
    import it, but it is no longer Google-specific: `config.provider` selects the
    format and `providers.py` owns the translation. Everything the rest of this
    plane does — hashing, replay, metering, abstention — is identical across
    vendors, which is the property that makes the vendor swappable.

    `transport` is injectable, so every capability built on this client is
    testable offline with no key, no network and no mocking library. That is not
    a convenience: `tests/test_untrusted_plane.py` are the reason the LLM plane can be
    refactored without a credit card.
    """

    def __init__(
        self,
        config: Optional[ModelConfig] = None,
        transport: Optional[Callable[[str, Dict[str, Any], str], Dict[str, Any]]] = None,
        cassette: Optional[Cassette] = None,
        ledger: Optional[UsageLedger] = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.config = config or ModelConfig()
        self.provider: Provider = resolve_provider(self.config.provider)
        # A config that named nothing inherits the resolved provider's own
        # defaults, so `ModelConfig()` is valid against any vendor.
        if not self.config.model:
            self.config.model = self.provider.default_model
        if not self.config.api_key_env:
            self.config.api_key_env = self.provider.api_key_env
        if not self.config.base_url:
            self.config.base_url = self.provider.base_url
        self.transport = transport
        self.ledger = ledger or UsageLedger()
        self._sleep = sleep
        if cassette is not None:
            self.cassette = cassette
        else:
            env = os.environ.get("VERITAS_MODEL_CASSETTE") or os.environ.get(
                "VERITAS_MODEL_CASSETTE_LEGACY"
            )
            self.cassette = Cassette(env) if env else Cassette()

    # -- introspection -----------------------------------------------------

    @property
    def key(self) -> str:
        return os.environ.get(self.config.api_key_env, "")

    @property
    def live(self) -> bool:
        """True when a real call could be made. False is a supported state."""
        return bool(self.key) or self.transport is not None

    def status(self) -> Dict[str, Any]:
        return {
            "provider": self.provider.name,
            "model": self.config.model,
            "capabilities": self.provider.capabilities.as_dict(),
            "key_present": bool(self.key),
            "key_env": self.config.api_key_env,
            "transport_injected": self.transport is not None,
            "cassette": str(self.cassette.path) if self.cassette.path else None,
            "cassette_entries": len(self.cassette.entries),
            "live": self.live,
            "degraded_mode": "deterministic N=3 fleet only" if not self.live else "",
            "interchangeable": sorted(PROVIDERS),
        }

    # -- the call ----------------------------------------------------------

    def request_hash(self, system: str, parts: Sequence[Part], schema: Optional[Dict[str, Any]]) -> str:
        """Content address of a request. **Includes the vendor.**

        Two vendors given the same prompt are two different requests and may
        return different text. Keying replay on the prompt alone would let a
        cassette recorded against one vendor be served as though it came from
        another — an evidence bundle that misattributes its own inputs.
        """
        material = json.dumps(
            {
                "v": self.provider.name,
                "m": self.config.model,
                "t": self.config.temperature,
                "s": system,
                "p": [p.digest_material() for p in parts],
                "schema": schema,
            },
            sort_keys=True,
        ).encode()
        return "g1:" + hashlib.sha256(material).hexdigest()[:40]

    def generate(
        self,
        system: str,
        parts: Sequence[Part],
        schema: Optional[Dict[str, Any]] = None,
        thinking_budget: Optional[int] = None,
    ) -> ModelReply:
        """One call. Returns a reply or an abstention; never raises."""
        key = self.request_hash(system, parts, schema)

        cached = self.cassette.get(key)
        if cached is not None and self.cassette.mode in ("auto", "replay"):
            self.ledger.record(
                self.config.model,
                calls=1,
                cache_hits=1,
                prompt_tokens=cached.usage.prompt_tokens,
                candidate_tokens=cached.usage.candidate_tokens,
            )
            return cached
        if self.cassette.mode == "replay":
            return ModelReply(
                error="cassette miss in replay mode; no live call permitted",
                model=self.config.model,
                request_hash=key,
            )
        if not self.live:
            return ModelReply(
                error=f"{self.config.api_key_env} not set; {self.provider.name} plane abstains",
                model=self.config.model,
                request_hash=key,
            )

        # A part this vendor cannot read is an abstention with a named reason,
        # not a malformed request and not a silently dropped page.
        try:
            self.provider.check_parts(parts)
        except UnsupportedPart as e:
            return ModelReply(error=str(e), model=self.config.model, request_hash=key)

        budget = thinking_budget if thinking_budget is not None else self.config.thinking_budget
        if budget is not None and not self.provider.capabilities.thinking_budget:
            budget = None  # declared unsupported; drop it rather than 400 the call

        body = self.provider.encode(
            system,
            parts,
            schema,
            self.config.temperature,
            self.config.max_output_tokens,
            budget,
            self.config.model,
        )

        started = time.time()
        reply = self._with_retries(body, key)
        reply.usage.wall_ms = (time.time() - started) * 1000.0
        reply.request_hash = key
        reply.model = self.config.model

        self.ledger.record(
            self.config.model,
            calls=1,
            prompt_tokens=reply.usage.prompt_tokens,
            candidate_tokens=reply.usage.candidate_tokens,
            thought_tokens=reply.usage.thought_tokens,
            wall_ms=reply.usage.wall_ms,
        )
        if self.cassette.mode in ("auto", "record"):
            self.cassette.put(key, reply)
        return reply

    def _with_retries(self, body: Dict[str, Any], key: str) -> ModelReply:
        last = "unknown"
        for attempt in range(self.config.max_retries):
            try:
                raw = self._post(body)
                return self._parse(raw)
            except _Retryable as e:
                last = str(e)
                if attempt < self.config.max_retries - 1:
                    self._sleep(self.config.backoff_s * (2**attempt))
            except Exception as e:  # non-retryable: auth, bad request, parse
                return ModelReply(error=f"{self.provider.name} abstained: {type(e).__name__}: {e}")
        return ModelReply(
            error=f"{self.provider.name} abstained after {self.config.max_retries} attempts: {last}"
        )

    def _post(self, body: Dict[str, Any]) -> Dict[str, Any]:
        if self.transport is not None:
            return self.transport(self.config.model, body, self.key)
        req = urllib.request.Request(
            self.provider.endpoint(self.config.model),
            data=json.dumps(body).encode(),
            headers=self.provider.headers(self.key),
        )
        try:
            with urllib.request.urlopen(req, timeout=self.config.timeout_s) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            if e.code in (408, 429, 500, 502, 503, 504):
                raise _Retryable(f"HTTP {e.code}") from e
            raise
        except urllib.error.URLError as e:
            raise _Retryable(f"network: {e.reason}") from e

    def _parse(self, raw: Dict[str, Any]) -> ModelReply:
        """Normalise a vendor response. Truncation is an error, not a short answer.

        The per-vendor decoding lives in `providers.py`; what stays here is the
        policy that applies to all of them — a truncated JSON document is a
        broken one, and every non-terminal finish reason is an abstention.
        """
        d = self.provider.decode(raw)
        usage = Usage(
            prompt_tokens=d.prompt_tokens,
            candidate_tokens=d.candidate_tokens,
            thought_tokens=d.thought_tokens,
            calls=1,
        )
        return ModelReply(
            text=d.text, error=d.error, finish_reason=d.finish_reason, usage=usage
        )


class _Retryable(Exception):
    pass
