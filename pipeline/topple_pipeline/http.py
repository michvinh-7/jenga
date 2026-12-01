"""Shared HTTP helper for the registry clients (OpenAlex, Crossref, PubMed)."""

from __future__ import annotations

import asyncio
import logging

import httpx

from topple_pipeline.config import contact_email, get_settings

log = logging.getLogger(__name__)

RETRY_DELAY = 1.0  # seconds; read at call time so tests can zero it
MAX_RETRY_AFTER = 30.0  # seconds: the longest Retry-After we wait (still only one retry)
retry_sleep = asyncio.sleep  # looked up at call time (tests record the delay)


def retry_delay(resp: httpx.Response | None) -> float:
    """The wait before the single retry: a 429/503's Retry-After in seconds (capped), else RETRY_DELAY."""
    if resp is not None and resp.status_code in (429, 503):
        try:
            seconds = float(resp.headers.get("retry-after", "").strip())
        except ValueError:
            seconds = -1.0
        if 0.0 <= seconds < float("inf"):  # also rejects NaN; an HTTP-date is not used
            return min(seconds, MAX_RETRY_AFTER)
    return RETRY_DELAY


class UpstreamError(Exception):
    """A registry could not be reached or answered badly."""


def make_client(transport: httpx.AsyncBaseTransport | None = None) -> httpx.AsyncClient:
    email = contact_email()
    ua = f"topple/0.1 (mailto:{email})" if email else "topple/0.1"
    return httpx.AsyncClient(timeout=15.0, headers={"User-Agent": ua}, transport=transport)


def polite_params(params: dict | None = None) -> dict:
    """Params plus `mailto` (Crossref/OpenAlex polite pool) when a contact email is set."""
    out = dict(params or {})
    email = contact_email()
    if email:
        out["mailto"] = email
    return out


def openalex_params(params: dict | None = None) -> dict:
    """polite_params plus `api_key` when OPENALEX_API_KEY is set (OpenAlex's own daily budget)."""
    out = polite_params(params)
    key = get_settings().openalex_api_key
    if key:
        out["api_key"] = key
    return out


async def get_json(client: httpx.AsyncClient, url: str, params: dict | None = None, *,
                   json_404: bool = False) -> dict | None:
    """None on 404. With json_404, a 404 whose body is not JSON (a proxy page) is an UpstreamError instead."""
    # Messages name only the host: the URL may carry query secrets.
    host = httpx.URL(url).host
    reason = ""
    delay = RETRY_DELAY
    for attempt in range(2):
        if attempt:
            await retry_sleep(delay)
        try:
            resp = await client.get(url, params=params)
        except httpx.TimeoutException:
            reason = f"{host} timed out"
            delay = RETRY_DELAY
            continue
        except httpx.TransportError:
            reason = f"could not connect to {host}"
            delay = RETRY_DELAY
            continue
        status = resp.status_code
        if status == 200:
            try:
                data = resp.json()
            except ValueError:
                raise UpstreamError(f"{host} returned a non-JSON response") from None
            if not isinstance(data, dict):
                raise UpstreamError(f"{host} returned an unexpected JSON shape")
            return data
        if status == 404:
            if json_404:
                try:
                    resp.json()
                except ValueError:
                    raise UpstreamError(f"{host} answered a non-JSON 404") from None
            return None
        if status == 429 or status >= 500:
            reason = f"{host} answered HTTP {status}"
            delay = retry_delay(resp)
            continue
        raise UpstreamError(f"{host} answered HTTP {status}")
    log.warning("upstream failure: %s", reason)
    raise UpstreamError(reason)
