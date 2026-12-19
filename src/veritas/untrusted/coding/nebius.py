"""Nebius Token Factory runtime boundary. Every model reply is untrusted.

There is no scripted fallback, alternate vendor, or model-authored verdict.
Only final JSON content is used; private reasoning traces are not retained.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

BASE_URL = "https://api.tokenfactory.nebius.com/v1"
DEFAULT_MODEL = "nvidia/nemotron-3-super-120b-a12b"


def response_format(payload, edit_style="lines"):
    """Request a provider schema for known contracts; local validation still decides."""
    text = {"type": "string"}
    if isinstance(payload, dict) and payload.get("editable_files") and "original_files" in payload:
        # A controlled live diagnostic failed to preserve a source backslash with
        # a string regex constraint, and preserved it without one. Enforce the
        # one-line rule locally; keep the provider schema structural.
        lines = {"type": "array", "maxItems": 3000, "items": {"type": "string"}}
        schema = {"type": "object", "additionalProperties": False, "required": ["summary", "edits"],
                  "properties": {"summary": {"type": "string", "minLength": 1, "maxLength": 4000},
                    "edits": {"type": "array", "minItems": 1, "maxItems": 30, "items": {
                        "type": "object", "additionalProperties": False,
                        "required": ["path", "old_lines", "new_lines"], "properties": {
                            "path": {"type": "string", "enum": payload["editable_files"]},
                            "old_lines": {**lines, "minItems": 1}, "new_lines": lines}}}}}
        name = "veritas_patch"
        if edit_style == "symbol":
            symbols = sorted({symbol for names in payload.get("available_symbols", {}).values() for symbol in names})
            if not symbols:
                raise ModelError("Symbol edit mode requires existing Python declarations")
            schema["properties"]["edits"]["items"] = {
                "type": "object", "additionalProperties": False, "required": ["path", "symbol", "new_lines"],
                "properties": {"path": {"type": "string", "enum": payload["editable_files"]},
                               "symbol": {"type": "string", "enum": symbols},
                               "new_lines": {**lines, "minItems": 1}}}
    elif isinstance(payload, dict) and "observed_status" in payload and payload.get("checks"):
        schema = {"type": "object", "additionalProperties": False,
                  "required": ["summary", "evidence_ids", "limitations"], "properties": {
                    "summary": text, "evidence_ids": {"type": "array", "items": {
                        "type": "string", "enum": [c["id"] for c in payload["checks"]]}},
                    "limitations": {"type": "array", "items": text}}}
        name = "veritas_explanation"
    else:
        return {"type": "json_object"}
    return {"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": schema}}


class ModelError(RuntimeError):
    """A failed model call must not turn into a successful candidate."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ModelError("Nebius redirect refused; credentials were not forwarded")


def _payload_text(payload):
    """Show source as source, avoiding a second layer of JSON string escapes."""
    if not isinstance(payload, dict) or not isinstance(payload.get("original_files"), dict):
        return json.dumps(payload, ensure_ascii=False)
    metadata = {k: v for k, v in payload.items() if k != "original_files"}
    parts = [json.dumps(metadata, ensure_ascii=False), "\nORIGINAL FILES (untrusted source text):"]
    for name, source in payload["original_files"].items():
        parts.extend(["\nFILE: " + name, "```", source, "```"])
    return "\n".join(parts)


class NebiusNemotron:
    mode = "live"

    def __init__(self, *, api_key=None, model=None, base_url=None, max_tokens=None, thinking=None, output_format=None, edit_style=None, transport=None, sleep=time.sleep):
        self.key = api_key if api_key is not None else os.environ.get("NEBIUS_API_KEY", "")
        self.model = model or os.environ.get("NEBIUS_MODEL", DEFAULT_MODEL)
        self.thinking = thinking if thinking is not None else os.environ.get("NEBIUS_THINKING", "auto")
        self.output_format = output_format if output_format is not None else os.environ.get("NEBIUS_OUTPUT_FORMAT", "json_object")
        self.edit_style = edit_style if edit_style is not None else os.environ.get("NEBIUS_EDIT_STYLE", "lines")
        if not isinstance(self.edit_style, str) or self.edit_style not in {"lines", "symbol"}:
            raise ModelError("NEBIUS_EDIT_STYLE must be lines or symbol")
        if not isinstance(self.output_format, str) or self.output_format not in {"json_object", "json_schema"}:
            raise ModelError("NEBIUS_OUTPUT_FORMAT must be json_object or json_schema")
        if not isinstance(self.thinking, str) or self.thinking not in {"auto", "on", "off"}:
            raise ModelError("NEBIUS_THINKING must be auto, on or off")
        self.base_url = (base_url or os.environ.get("NEBIUS_BASE_URL", BASE_URL)).rstrip("/")
        configured_tokens = max_tokens if max_tokens is not None else os.environ.get("NEBIUS_MAX_TOKENS", "8192")
        try:
            self.max_tokens = int(configured_tokens)
        except (TypeError, ValueError, OverflowError):
            raise ModelError("NEBIUS_MAX_TOKENS must be an integer from 512 to 32768") from None
        if (isinstance(configured_tokens, bool) or str(self.max_tokens) != str(configured_tokens)
                or not 512 <= self.max_tokens <= 32768):
            raise ModelError("NEBIUS_MAX_TOKENS must be an integer from 512 to 32768")
        url = urllib.parse.urlsplit(self.base_url)
        host = url.hostname or ""
        if (url.scheme != "https" or url.username or url.password or url.port
                or url.query or url.fragment or url.path != "/v1"
                or not (host == "api.tokenfactory.nebius.com"
                        or (host.startswith("api.tokenfactory.") and host.endswith(".nebius.com")))):
            raise ModelError("NEBIUS_BASE_URL must be an HTTPS Nebius Token Factory /v1 endpoint")
        if not self.model.lower().startswith("nvidia/") or "nemotron" not in self.model.lower():
            raise ModelError("VERITAS coding requires an NVIDIA Nemotron model")
        if not self.key:
            raise ModelError("Set NEBIUS_API_KEY in the environment to run live Nemotron inference")
        self.transport = transport or self._http
        self.sleep = sleep
        self.receipts = []

    def _http(self, request):
        opener = urllib.request.build_opener(_NoRedirect)
        with opener.open(request, timeout=120) as response:
            raw = response.read(2_000_001)
            if len(raw) > 2_000_000:
                raise ModelError("Nebius response exceeded 2 MB")
            return json.loads(raw), dict(response.headers)

    def complete(self, system, payload):
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": _payload_text(payload)}],
            "temperature": 1.0 if "nemotron-3-super" in self.model.lower() else 0.2,
            "max_tokens": self.max_tokens,
            "response_format": response_format(payload, self.edit_style) if self.output_format == "json_schema" else {"type": "json_object"},
        }
        # NVIDIA's Super model card recommends these settings for reasoning,
        # tool use and coding: huggingface.co/nvidia/NVIDIA-Nemotron-3-Super-120B-A12B-FP8
        if "nemotron-3-super" in self.model.lower():
            body["top_p"] = 0.95
        if self.thinking != "auto":
            body["chat_template_kwargs"] = {"enable_thinking": self.thinking == "on"}
            if self.thinking == "off":
                body["temperature"] = 0
        encoded = json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            self.base_url + "/chat/completions", data=encoded,
            headers={"Authorization": "Bearer " + self.key, "Content-Type": "application/json"},
        )
        started = time.monotonic()
        for retry in range(3):
            try:
                raw, headers = self.transport(request)
                break
            except urllib.error.HTTPError as error:
                if error.code in {429, 500, 502, 503, 504} and retry < 2:
                    self.sleep(2 ** retry)
                    continue
                # Response bodies can echo prompts or credentials. Never persist them.
                raise ModelError(f"Nebius HTTP {error.code}; inference failed") from None
            except (urllib.error.URLError, TimeoutError, OSError, ValueError):
                raise ModelError("Nebius transport failed or returned invalid JSON") from None
        if not isinstance(raw, dict):
            raise ModelError("Nebius returned a non-object response")
        receipt = {
            "provider": "Nebius Token Factory", "mode": self.mode, "endpoint": self.base_url,
            "requested_model": self.model, "served_model": raw.get("model"),
            "max_tokens": self.max_tokens,
            "sampling": {"temperature": body["temperature"], "top_p": body.get("top_p")},
            "thinking_requested": self.thinking,
            "edit_style": self.edit_style,
            "response_format": body["response_format"]["type"],
            "response_schema_sha256": hashlib.sha256(json.dumps(body["response_format"], sort_keys=True).encode()).hexdigest(),
            "response_id": raw.get("id"),
            "request_id": headers.get("x-request-id") or headers.get("X-Request-Id"),
            "usage": raw.get("usage", {}), "elapsed_ms": round((time.monotonic() - started) * 1000),
            "request_sha256": hashlib.sha256(encoded).hexdigest(),
        }
        self.receipts.append(receipt)
        served = raw.get("model", "")
        if not isinstance(served, str) or not served.lower().startswith("nvidia/") or "nemotron" not in served.lower():
            raise ModelError("Nebius response did not identify an NVIDIA Nemotron model")
        choices = raw.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise ModelError("Nebius returned no completion")
        choice = choices[0]
        receipt["finish_reason"] = choice.get("finish_reason")
        if choice.get("finish_reason") != "stop":
            raise ModelError("Nemotron response was truncated or did not finish normally")
        message = choice.get("message") or {}
        content = message.get("content") if isinstance(message, dict) else None
        try:
            result = json.loads(content)
        except (TypeError, ValueError):
            raise ModelError("Nemotron final content was not valid JSON") from None
        if not isinstance(result, dict):
            raise ModelError("Nemotron final JSON must be an object")
        return result

    def redact(self, value):
        return value.replace(self.key, "[REDACTED]") if self.key else value
