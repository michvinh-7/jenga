"""Gemini generateContent client (function calling only). Same `call_tool` contract as ClaudeClient."""

from __future__ import annotations

import logging

import httpx

from topple_pipeline import http
from topple_pipeline.claude import ClaudeError, SpendMeter

log = logging.getLogger(__name__)

API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"

# JSON-Schema keywords Gemini's function `parameters` (an OpenAPI subset) does not accept.
_DROP = {"additionalProperties", "$schema", "$id", "$defs", "definitions", "title", "default", "examples"}


def to_gemini_schema(schema: object) -> object:
    """The tool's JSON Schema with the keywords Gemini rejects removed, recursively."""
    if isinstance(schema, dict):
        return {k: to_gemini_schema(v) for k, v in schema.items() if k not in _DROP}
    if isinstance(schema, list):
        return [to_gemini_schema(v) for v in schema]
    return schema


class GeminiClient:
    def __init__(self, client: httpx.AsyncClient, api_key: str | None, meter: SpendMeter):
        self.client = client
        self._api_key = api_key
        self.meter = meter

    def __repr__(self) -> str:
        return "GeminiClient(...)"

    async def call_tool(
        self, model: str, system: str, user: str, tool: dict, max_tokens: int,
        *, effort: str = "low", timeout: float = 90.0,
    ) -> dict:
        if not self._api_key:
            raise ClaudeError("Gemini isn't configured", "config")
        name = tool["name"]
        body = {
            "systemInstruction": {"parts": [{"text": f"{system}\n\nRespond only by calling the {name} function exactly once."}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "tools": [{"functionDeclarations": [{
                "name": name,
                "description": tool.get("description", ""),
                "parameters": to_gemini_schema(tool.get("input_schema", {"type": "object"})),
            }]}],
            "toolConfig": {"functionCallingConfig": {"mode": "ANY", "allowedFunctionNames": [name]}},
            "generationConfig": {"maxOutputTokens": max_tokens},
        }
        # The key travels in a header, never in the URL, so it can't end up in a logged URL.
        headers = {"x-goog-api-key": self._api_key, "content-type": "application/json"}
        resp = await self._post(f"{API_BASE}/{model}:generateContent", body, headers, timeout)
        try:
            data = resp.json()
        except ValueError:
            raise ClaudeError("Gemini returned an unreadable response") from None
        if not isinstance(data, dict):
            raise ClaudeError("Gemini returned an unreadable response")

        self._meter_usage(model, data.get("usageMetadata"))

        fb = data.get("promptFeedback")
        if isinstance(fb, dict) and fb.get("blockReason"):
            raise ClaudeError("Gemini declined to process this content", "refusal")
        cands = data.get("candidates")
        cand = cands[0] if isinstance(cands, list) and cands and isinstance(cands[0], dict) else None
        if cand is None:
            raise ClaudeError(f"Gemini did not call the {name} function")
        reason = cand.get("finishReason")
        if reason in ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION"):
            raise ClaudeError("Gemini declined to process this content", "refusal")
        if reason == "MAX_TOKENS":
            raise ClaudeError("Gemini's answer was cut off (max_tokens reached)")
        content = cand.get("content")
        parts = content.get("parts") if isinstance(content, dict) else None
        for part in parts or []:
            call = part.get("functionCall") if isinstance(part, dict) else None
            if isinstance(call, dict) and call.get("name") == name and isinstance(call.get("args"), dict):
                return call["args"]
        raise ClaudeError(f"Gemini did not call the {name} function")

    def _meter_usage(self, model: str, usage: object) -> None:
        """Record spend; never raises (the money is already spent). Thinking tokens are billed as output."""
        if not isinstance(usage, dict):
            log.warning("Gemini response had no usable usage; spend not recorded")
            return
        try:
            tin = int(usage.get("promptTokenCount") or 0)
            tout = int(usage.get("candidatesTokenCount") or 0) + int(usage.get("thoughtsTokenCount") or 0)
        except (TypeError, ValueError):
            log.warning("skipping malformed Gemini usage entry")
            return
        try:
            self.meter.record(model, tin, tout)
        except Exception:  # noqa: BLE001 - metering must not fail a paid call
            log.warning("could not record Gemini spend")

    async def _post(self, url: str, body: dict, headers: dict, timeout: float) -> httpx.Response:
        """One retry on 429/5xx or a failed connection; a timeout is never retried (it may be billed)."""
        reason = ""
        delay = http.RETRY_DELAY
        for attempt in range(2):
            if attempt:
                await http.retry_sleep(delay)
            try:
                resp = await self.client.post(url, json=body, headers=headers, timeout=timeout)
            except httpx.TimeoutException:
                raise ClaudeError("Gemini timed out", "timeout") from None
            except httpx.TransportError:
                reason = "could not reach Gemini"
                delay = http.RETRY_DELAY
                continue
            if resp.status_code == 200:
                return resp
            if resp.status_code == 429 or resp.status_code >= 500:
                reason = f"Gemini answered HTTP {resp.status_code}"
                delay = http.retry_delay(resp)
                continue
            raise ClaudeError(f"Gemini answered HTTP {resp.status_code}", "http")
        raise ClaudeError(reason, "http")
