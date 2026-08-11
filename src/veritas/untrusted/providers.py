"""The wire formats, one per vendor — and an honest statement of what each can do.

Position in the trust model: *below the lattice*, like everything else in this
plane. A provider translates a neutral request into a vendor's HTTP body and a
vendor's HTTP response back into a `Usage` and a string. Nothing here can emit a
verdict, and swapping one for another cannot change one, because the verdict is
computed by the deterministic plane from the text either of them returns.

**Why this file exists rather than a hard-coded endpoint.** The original client
spoke only to Google, and the pitch was built on "why this needs Gemini
specifically". That argument was strategically backwards: it made a
single-vendor dependency into a headline, invited the obvious objection ("what
happens when Google changes the terms?"), and obscured the actual claim. The
actual claim is stronger and this file is what makes it checkable —

    *the untrusted plane is interchangeable; the gate is the product.*

A reviewer can run the same demo against three vendors and get the same
verdicts, because the verdicts never came from the vendor.

**Capabilities are declared, not assumed.** The three APIs genuinely differ: all
read images, not all read PDFs natively through the same surface. Pretending
parity would mean an ingest that silently mangles a document on one vendor and
not another — a correctness difference hidden behind a config flag. So each
provider declares what it accepts, `Part` carries a MIME type, and a request the
provider cannot honour becomes an **abstention with a named reason** rather than
a malformed call. Declaring a limit is cheaper than discovering it at a demo.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

#: Public list prices, USD per 1M (input, output) tokens, from each vendor's
#: pricing page at time of writing. Used only to *report* an estimated cost:
#: published numbers go stale, so every figure derived from them is labelled an
#: estimate and no decision depends on one.
_PRICES: Dict[str, Tuple[float, float]] = {
    # Google
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-2.5-pro": (1.25, 10.00),
    "gemini-2.0-flash": (0.10, 0.40),
    # OpenAI
    "gpt-5": (1.25, 10.00),
    "gpt-5-mini": (0.25, 2.00),
    "gpt-4.1": (2.00, 8.00),
    "gpt-4.1-mini": (0.40, 1.60),
    # Anthropic
    "claude-sonnet-4-6": (3.00, 15.00),
    "claude-haiku-4-5": (1.00, 5.00),
}


class UnsupportedPart(Exception):
    """A part this vendor cannot accept. Becomes an abstention, never a crash."""


@dataclass(frozen=True)
class Capabilities:
    """What a vendor's chosen surface actually accepts.

    `documents` is the one that matters commercially: reading a 300-page
    supplier PDF without a human retyping it is the front door of this product,
    and it is not uniformly available across vendors' chat surfaces.
    """

    images: bool = True
    documents: bool = False
    #: Server-side JSON-schema enforcement (as opposed to "we asked politely").
    structured_output: bool = True
    #: A per-request reasoning budget the caller can set.
    thinking_budget: bool = False

    def as_dict(self) -> Dict[str, Any]:
        return {
            "images": self.images,
            "documents": self.documents,
            "structured_output": self.structured_output,
            "thinking_budget": self.thinking_budget,
        }


@dataclass(frozen=True)
class Decoded:
    """A vendor response, normalised. `error` set means abstention."""

    text: str = ""
    error: str = ""
    finish_reason: str = ""
    prompt_tokens: int = 0
    candidate_tokens: int = 0
    thought_tokens: int = 0


@dataclass(frozen=True)
class Provider:
    """One vendor's wire format. Stateless; holds no key and no socket."""

    name: str
    api_key_env: str
    base_url: str
    default_model: str
    capabilities: Capabilities

    # -- request -----------------------------------------------------------

    def endpoint(self, model: str) -> str:  # pragma: no cover - overridden
        raise NotImplementedError

    def headers(self, key: str) -> Dict[str, str]:  # pragma: no cover - overridden
        raise NotImplementedError

    def encode(
        self,
        system: str,
        parts: Sequence[Any],
        schema: Optional[Dict[str, Any]],
        temperature: float,
        max_output_tokens: int,
        thinking_budget: Optional[int],
        model: str,
    ) -> Dict[str, Any]:  # pragma: no cover - overridden
        raise NotImplementedError

    # -- response ----------------------------------------------------------

    def decode(self, raw: Dict[str, Any]) -> Decoded:  # pragma: no cover - overridden
        raise NotImplementedError

    def demo_envelope(self, text: str, prompt_tokens: int, out_tokens: int) -> Dict[str, Any]:
        """A recorded reply in *this vendor's* response shape.

        The scripted transcript that powers `showtime` offline is injected at the
        HTTP seam, not above it, so the real parser runs on it. That fidelity is
        the reason the demo is honest — and it means a recorded transcript has to
        be expressible in whichever wire format is active.
        """
        raise NotImplementedError  # pragma: no cover - overridden

    def schema_props(self, body: Dict[str, Any]) -> set:
        """Property names of the response schema carried by an encoded body.

        The recorded transcript that drives the offline demo routes on *what was
        asked for*, and each vendor carries the request schema somewhere
        different. Keeping the extraction beside the encoding is what lets the
        demo run unchanged against any of them.
        """
        raise NotImplementedError  # pragma: no cover - overridden

    # -- shared ------------------------------------------------------------

    def price(self, model: str) -> Tuple[float, float]:
        return _PRICES.get(model, _PRICES[self.default_model])

    def check_parts(self, parts: Sequence[Any]) -> None:
        """Raise `UnsupportedPart` for anything this vendor cannot read."""
        for p in parts:
            mime = getattr(p, "mime_type", "") or ""
            if getattr(p, "text", None) is not None:
                continue
            if mime == "application/pdf" and not self.capabilities.documents:
                raise UnsupportedPart(
                    f"{self.name} does not accept PDF documents on this surface; "
                    f"convert to page images or select a provider with document support"
                )
            if mime.startswith("image/") and not self.capabilities.images:
                raise UnsupportedPart(f"{self.name} does not accept images")

    def as_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "api_key_env": self.api_key_env,
            "default_model": self.default_model,
            "capabilities": self.capabilities.as_dict(),
        }


# --------------------------------------------------------------------------
# Google
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class GoogleProvider(Provider):
    name: str = "google"
    api_key_env: str = "GEMINI_API_KEY"
    base_url: str = "https://generativelanguage.googleapis.com/v1beta/models"
    default_model: str = "gemini-2.5-flash"
    capabilities: Capabilities = field(
        default_factory=lambda: Capabilities(
            images=True, documents=True, structured_output=True, thinking_budget=True
        )
    )

    def endpoint(self, model: str) -> str:
        return f"{self.base_url}/{model}:generateContent"

    def headers(self, key: str) -> Dict[str, str]:
        return {"content-type": "application/json", "x-goog-api-key": key}

    def encode(self, system, parts, schema, temperature, max_output_tokens, thinking_budget, model):
        gen: Dict[str, Any] = {
            "temperature": temperature,
            "maxOutputTokens": max_output_tokens,
        }
        if schema is not None:
            gen["responseMimeType"] = "application/json"
            gen["responseSchema"] = schema
        if thinking_budget is not None:
            gen["thinkingConfig"] = {"thinkingBudget": thinking_budget}
        return {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [_google_part(p) for p in parts]}],
            "generationConfig": gen,
        }

    def decode(self, raw: Dict[str, Any]) -> Decoded:
        cands = raw.get("candidates") or []
        um = raw.get("usageMetadata") or {}
        usage = dict(
            prompt_tokens=int(um.get("promptTokenCount", 0)),
            candidate_tokens=int(um.get("candidatesTokenCount", 0)),
            thought_tokens=int(um.get("thoughtsTokenCount", 0)),
        )
        if not cands:
            fb = (raw.get("promptFeedback") or {}).get("blockReason", "")
            return Decoded(error=f"no candidate returned{f' ({fb})' if fb else ''}", **usage)
        c0 = cands[0]
        finish = c0.get("finishReason", "")
        text = "".join(
            p.get("text", "") for p in (c0.get("content", {}).get("parts") or []) if "text" in p
        )
        if finish == "MAX_TOKENS":
            return Decoded(
                error="output truncated at max_output_tokens", finish_reason=finish, **usage
            )
        if finish and finish != "STOP":
            return Decoded(error=f"finish_reason={finish}", finish_reason=finish, **usage)
        return Decoded(text=text, finish_reason=finish, **usage)

    def demo_envelope(self, text: str, prompt_tokens: int, out_tokens: int) -> Dict[str, Any]:
        return {
            "candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}],
            "usageMetadata": {
                "promptTokenCount": prompt_tokens,
                "candidatesTokenCount": out_tokens,
            },
        }

    def schema_props(self, body: Dict[str, Any]) -> set:
        schema = (body.get("generationConfig") or {}).get("responseSchema") or {}
        return set((schema.get("properties") or {}).keys())


def _google_part(p: Any) -> Dict[str, Any]:
    if getattr(p, "text", None) is not None:
        return {"text": p.text}
    return {"inlineData": {"mimeType": p.mime_type, "data": p.data_b64}}


# --------------------------------------------------------------------------
# OpenAI
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class OpenAIProvider(Provider):
    name: str = "openai"
    api_key_env: str = "OPENAI_API_KEY"
    base_url: str = "https://api.openai.com/v1"
    default_model: str = "gpt-5-mini"
    #: `documents=False` is a statement about *this surface*: chat/completions
    #: takes images, not raw PDFs. Declared rather than discovered at a demo.
    capabilities: Capabilities = field(
        default_factory=lambda: Capabilities(
            images=True, documents=False, structured_output=True, thinking_budget=False
        )
    )

    def endpoint(self, model: str) -> str:
        return f"{self.base_url}/chat/completions"

    def headers(self, key: str) -> Dict[str, str]:
        return {"content-type": "application/json", "authorization": f"Bearer {key}"}

    def encode(self, system, parts, schema, temperature, max_output_tokens, thinking_budget, model):
        body: Dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": [_openai_part(p) for p in parts]},
            ],
            "max_completion_tokens": max_output_tokens,
        }
        # Reasoning models reject a non-default temperature outright; sending it
        # would turn a working call into a 400 for the sake of a value that is
        # already the default.
        if not model.startswith("gpt-5"):
            body["temperature"] = temperature
        if schema is not None:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "veritas_reply",
                    "strict": False,
                    "schema": _openai_schema(schema),
                },
            }
        return body

    def decode(self, raw: Dict[str, Any]) -> Decoded:
        u = raw.get("usage") or {}
        usage = dict(
            prompt_tokens=int(u.get("prompt_tokens", 0)),
            candidate_tokens=int(u.get("completion_tokens", 0)),
            thought_tokens=int((u.get("completion_tokens_details") or {}).get("reasoning_tokens", 0)),
        )
        choices = raw.get("choices") or []
        if not choices:
            return Decoded(error="no choice returned", **usage)
        c0 = choices[0]
        finish = c0.get("finish_reason", "") or ""
        text = (c0.get("message") or {}).get("content") or ""
        if finish == "length":
            return Decoded(
                error="output truncated at max_completion_tokens", finish_reason=finish, **usage
            )
        if finish and finish not in ("stop",):
            return Decoded(error=f"finish_reason={finish}", finish_reason=finish, **usage)
        return Decoded(text=text, finish_reason=finish, **usage)

    def demo_envelope(self, text: str, prompt_tokens: int, out_tokens: int) -> Dict[str, Any]:
        return {
            "choices": [{"message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": out_tokens},
        }

    def schema_props(self, body: Dict[str, Any]) -> set:
        schema = ((body.get("response_format") or {}).get("json_schema") or {}).get("schema") or {}
        return set((schema.get("properties") or {}).keys())


def _openai_part(p: Any) -> Dict[str, Any]:
    if getattr(p, "text", None) is not None:
        return {"type": "text", "text": p.text}
    return {"type": "image_url", "image_url": {"url": f"data:{p.mime_type};base64,{p.data_b64}"}}


def _openai_schema(schema: Dict[str, Any]) -> Dict[str, Any]:
    """OpenAI's structured-output validator rejects a few shapes Gemini accepts.

    Object schemas must carry `additionalProperties: false`, and Gemini's
    upper-case `type` spellings are not recognised. Normalising here keeps one
    schema definition in the callers rather than three.
    """
    if not isinstance(schema, dict):
        return schema
    out: Dict[str, Any] = {}
    for k, v in schema.items():
        if k == "type" and isinstance(v, str):
            out[k] = v.lower()
        elif isinstance(v, dict):
            out[k] = _openai_schema(v)
        elif isinstance(v, list):
            out[k] = [_openai_schema(x) if isinstance(x, dict) else x for x in v]
        else:
            out[k] = v
    if str(out.get("type", "")).lower() == "object":
        out.setdefault("additionalProperties", False)
    return out


# --------------------------------------------------------------------------
# Anthropic
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class AnthropicProvider(Provider):
    name: str = "anthropic"
    api_key_env: str = "ANTHROPIC_API_KEY"
    base_url: str = "https://api.anthropic.com/v1"
    default_model: str = "claude-sonnet-4-6"
    capabilities: Capabilities = field(
        default_factory=lambda: Capabilities(
            images=True, documents=True, structured_output=False, thinking_budget=True
        )
    )

    def endpoint(self, model: str) -> str:
        return f"{self.base_url}/messages"

    def headers(self, key: str) -> Dict[str, str]:
        return {
            "content-type": "application/json",
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
        }

    def encode(self, system, parts, schema, temperature, max_output_tokens, thinking_budget, model):
        sys_text = system
        if schema is not None:
            # No server-side schema enforcement on this surface, so the contract
            # is stated in the prompt and validated by us on the way back. The
            # client validates every parse regardless of vendor, which is why
            # this degradation is safe rather than merely tolerable.
            sys_text = (
                f"{system}\n\nReply with ONLY a JSON object matching this schema, "
                f"no prose and no code fence:\n{json.dumps(schema)}"
            )
        body: Dict[str, Any] = {
            "model": model,
            "max_tokens": max_output_tokens,
            "system": sys_text,
            "messages": [{"role": "user", "content": [_anthropic_part(p) for p in parts]}],
            "temperature": temperature,
        }
        if thinking_budget is not None and thinking_budget > 0:
            body["thinking"] = {"type": "enabled", "budget_tokens": thinking_budget}
            # Extended thinking requires the default temperature.
            body.pop("temperature", None)
        return body

    def decode(self, raw: Dict[str, Any]) -> Decoded:
        u = raw.get("usage") or {}
        usage = dict(
            prompt_tokens=int(u.get("input_tokens", 0)),
            candidate_tokens=int(u.get("output_tokens", 0)),
            thought_tokens=0,
        )
        blocks = raw.get("content") or []
        if not blocks:
            return Decoded(error="no content returned", **usage)
        text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        stop = raw.get("stop_reason", "") or ""
        if stop == "max_tokens":
            return Decoded(error="output truncated at max_tokens", finish_reason=stop, **usage)
        if stop and stop not in ("end_turn", "stop_sequence"):
            return Decoded(error=f"stop_reason={stop}", finish_reason=stop, **usage)
        return Decoded(text=text, finish_reason=stop, **usage)

    def demo_envelope(self, text: str, prompt_tokens: int, out_tokens: int) -> Dict[str, Any]:
        return {
            "content": [{"type": "text", "text": text}],
            "stop_reason": "end_turn",
            "usage": {"input_tokens": prompt_tokens, "output_tokens": out_tokens},
        }

    def schema_props(self, body: Dict[str, Any]) -> set:
        # This surface has no schema field, so `encode` appends the schema to the
        # system prompt; recover it from the trailing JSON object.
        system = body.get("system") or ""
        start = system.find("{", system.find("matching this schema"))
        if start < 0:
            return set()
        try:
            schema = json.loads(system[start:])
        except Exception:
            return set()
        return set((schema.get("properties") or {}).keys())


def _anthropic_part(p: Any) -> Dict[str, Any]:
    if getattr(p, "text", None) is not None:
        return {"type": "text", "text": p.text}
    kind = "document" if p.mime_type == "application/pdf" else "image"
    return {
        "type": kind,
        "source": {"type": "base64", "media_type": p.mime_type, "data": p.data_b64},
    }


# --------------------------------------------------------------------------
# Registry
# --------------------------------------------------------------------------

PROVIDERS: Dict[str, Provider] = {
    "google": GoogleProvider(),
    "openai": OpenAIProvider(),
    "anthropic": AnthropicProvider(),
}

#: Order used when no provider is named. Not a quality ranking: it is the order
#: in which a key, if present, is most likely to be the one the operator meant
#: for this plane. `VERITAS_MODEL_PROVIDER` overrides it and is checked first.
PREFERENCE = ("google", "openai", "anthropic")


def get_provider(name: str) -> Provider:
    key = (name or "").strip().lower()
    if key not in PROVIDERS:
        raise KeyError(f"unknown provider {name!r}; expected one of {sorted(PROVIDERS)}")
    return PROVIDERS[key]


def resolve_provider(name: Optional[str] = None, env: Optional[Dict[str, str]] = None) -> Provider:
    """Pick a provider: explicit name, then `VERITAS_MODEL_PROVIDER`, then a key.

    Returning the first *credentialled* vendor rather than a fixed default is
    what makes "bring your own model" true in practice instead of in a README.
    With no keys at all this still returns a provider — the plane then abstains
    with a named reason, which is a supported state, not a failure.
    """
    import os

    e = env if env is not None else dict(os.environ)
    if name:
        return get_provider(name)
    declared = e.get("VERITAS_MODEL_PROVIDER", "").strip().lower()
    if declared:
        return get_provider(declared)
    for candidate in PREFERENCE:
        if e.get(PROVIDERS[candidate].api_key_env):
            return PROVIDERS[candidate]
    return PROVIDERS[PREFERENCE[0]]


def capability_matrix() -> List[Dict[str, Any]]:
    """What each vendor can do, for `veritas model-status` and the evidence pack."""
    return [PROVIDERS[n].as_dict() for n in PREFERENCE]
