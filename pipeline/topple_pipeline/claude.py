"""Claude Messages API client (tool use only) and the daily spend meter."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime, timezone

import httpx

from topple_pipeline import http
from topple_pipeline.store import Store

log = logging.getLogger(__name__)

API_URL = "https://api.anthropic.com/v1/messages"

# USD per million input/output tokens. Verified 2026-11-28.
PRICES: dict[str, tuple[float, float]] = {
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-opus-5-5": (4.0, 20.0),
    # Documented refusal-fallback targets.
    "claude-opus-4-8": (5.0, 25.0),
    "claude-opus-5": (5.0, 25.0),
    # Gemini. From fragmentary snapshots of Google's pricing page on 2026-11-30: confirm against
    # https://ai.google.dev/gemini-api/docs/pricing before trusting. Unlisted models are priced at the
    # most expensive entry here (see SpendMeter.record), which only makes the budget stricter.
    "gemini-3.5-flash": (0.75, 4.50),
    "gemini-3.1-pro-preview": (2.0, 12.0),
}


class ClaudeError(Exception):
    """A Claude call failed; the message is safe to show (never contains the key).

    `kind`: "timeout" (no answer in time), "refusal", "http" (an HTTP error status or the API
    could not be reached), "invalid" (an answer we cannot use) or "config" (no API key)."""

    def __init__(self, message: str, kind: str = "invalid"):
        super().__init__(message)
        self.kind = kind


def _today() -> date:
    return datetime.now(timezone.utc).date()


class _RunSpend:
    __slots__ = ("usd",)

    def __init__(self) -> None:
        self.usd = 0.0


# The spend of the run this task belongs to. A task copies the context it was created in, so
# every stage task of one run shares the run's accumulator and concurrent runs never share one.
_RUN_SPEND: ContextVar[_RunSpend | None] = ContextVar("topple_run_spend", default=None)


@contextmanager
def run_scope() -> Iterator[None]:
    """Start a per-run spend accumulator for the current task and the tasks it creates."""
    token = _RUN_SPEND.set(_RunSpend())
    try:
        yield
    finally:
        _RUN_SPEND.reset(token)


class SpendMeter:
    def __init__(self, store: Store, cap_usd: float, *, to_store: bool = True):
        self.store = store
        self.cap_usd = cap_usd
        # False for a visitor's own key: their spend is theirs, so it never counts against the public daily cap
        # (the per-run budget still applies, through the run scope).
        self.to_store = to_store

    def record(self, model: str, input_tokens: int, output_tokens: int) -> float:
        prices = PRICES.get(model)
        if prices is None:
            prices = max(PRICES.values(), key=lambda p: p[0] + p[1])
            log.warning("unknown model %r: pricing at the most expensive known model", model)
        cost = input_tokens / 1e6 * prices[0] + output_tokens / 1e6 * prices[1]
        run = _RUN_SPEND.get()
        if run is not None:
            run.usd += cost
        if self.to_store:
            self.store.add_spend(_today(), cost)
        return cost

    def run_spent(self) -> float:
        """USD recorded so far inside the current `run_scope` (0 outside one)."""
        run = _RUN_SPEND.get()
        return run.usd if run is not None else 0.0

    def remaining_today(self) -> float:
        return max(0.0, self.cap_usd - self.store.spend_on(_today()))

    def cap_reached(self) -> bool:
        return self.remaining_today() <= 0.0


class ClaudeClient:
    def __init__(self, client: httpx.AsyncClient, api_key: str | None, meter: SpendMeter):
        self.client = client
        self._api_key = api_key
        self.meter = meter

    def __repr__(self) -> str:
        return "ClaudeClient(...)"

    async def call_tool(
        self, model: str, system: str, user: str, tool: dict, max_tokens: int,
        *, effort: str = "low", timeout: float = 90.0,
    ) -> dict:
        if not self._api_key:
            raise ClaudeError("Claude isn't configured", "config")
        name = tool["name"]
        body = {
            "model": model,
            "max_tokens": max_tokens,
            "system": f"{system}\n\nRespond only by calling the {name} tool exactly once.",
            "messages": [{"role": "user", "content": user}],
            "tools": [tool],
            "tool_choice": {"type": "auto"},
            "output_config": {"effort": effort},
            "fallbacks": "default",
        }
        headers = {
            "x-api-key": self._api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
            "anthropic-beta": "server-side-fallback-2026-07-01",
        }
        resp = await self._post(body, headers, timeout)
        try:
            data = resp.json()
        except ValueError:
            raise ClaudeError("Claude returned an unreadable response") from None
        if not isinstance(data, dict):
            raise ClaudeError("Claude returned an unreadable response")

        self._meter_usage(model, data.get("usage"))

        stop = data.get("stop_reason")
        if stop == "refusal":
            raise ClaudeError("Claude declined to process this content", "refusal")
        if stop == "max_tokens":
            raise ClaudeError("Claude's answer was cut off (max_tokens reached)")
        for block in data.get("content") or []:
            if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("name") == name:
                inp = block.get("input")
                if isinstance(inp, dict):
                    return inp
        raise ClaudeError(f"Claude did not call the {name} tool")

    def _meter_usage(self, model: str, usage: object) -> None:
        """Record spend for every attempt; never raises (the money is already spent).

        With server-side fallback, `usage.iterations` lists each attempt with its
        own model and tokens (declined attempts are billed too); top-level usage
        is only the last attempt, so it is used only when there are no iterations
        or none of them is readable.
        Cache tokens are ignored (no caching is used). A timeout or 5xx after the
        server began work may be billed without visible usage, so the daily cap
        needs a margin.
        """
        if not isinstance(usage, dict):
            log.warning("Claude response had no usable usage; spend not recorded")
            return
        iterations = usage.get("iterations")
        if isinstance(iterations, list) and iterations:
            entries = [(e.get("model"), e) if isinstance(e, dict) else (None, e) for e in iterations]
            if self._record_all(entries):
                return
            # every iteration was malformed: the top-level usage beats recording nothing
        self._record_all([(model, usage)])

    def _record_all(self, entries: list) -> int:
        """Record each (model, usage) entry; the number recorded. Never raises."""
        done = 0
        for entry_model, entry in entries:
            try:
                tokens = int(entry["input_tokens"]), int(entry["output_tokens"])
            except Exception:  # noqa: BLE001 - metering must not fail a paid call
                log.warning("skipping malformed Claude usage entry")
                continue
            try:
                self.meter.record(str(entry_model), *tokens)
                done += 1
            except Exception:  # noqa: BLE001
                log.warning("could not record Claude spend")
                done += 1  # well-formed; a store failure must not double-count via the fallback
        return done

    async def _post(self, body: dict, headers: dict, timeout: float) -> httpx.Response:
        """One retry on 429/5xx or a failed connection. A timeout is never retried: the call may
        already be billed, and a second 240 s extraction attempt would hold a run slot for minutes."""
        reason = ""
        delay = http.RETRY_DELAY
        for attempt in range(2):
            if attempt:
                await http.retry_sleep(delay)
            try:
                resp = await self.client.post(API_URL, json=body, headers=headers, timeout=timeout)
            except httpx.TimeoutException:
                raise ClaudeError("Claude timed out", "timeout") from None
            except httpx.TransportError:
                reason = "could not reach Claude"
                delay = http.RETRY_DELAY
                continue
            if resp.status_code == 200:
                return resp
            if resp.status_code == 429 or resp.status_code >= 500:
                reason = f"Claude answered HTTP {resp.status_code}"
                delay = http.retry_delay(resp)  # Retry-After on 429/503, capped at 30 s
                continue
            raise ClaudeError(f"Claude answered HTTP {resp.status_code}", "http")
        raise ClaudeError(reason, "http")
