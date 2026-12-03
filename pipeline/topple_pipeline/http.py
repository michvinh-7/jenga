"""Shared HTTP helper for the registry clients (OpenAlex, Crossref, PubMed)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
import weakref

import httpx

from topple_pipeline.config import contact_email, get_settings

log = logging.getLogger(__name__)

RETRY_DELAY = 1.0  # seconds; read at call time so tests can zero it
MAX_RETRY_AFTER = 30.0  # seconds: the longest Retry-After we wait (still only one retry)
retry_sleep = asyncio.sleep  # looked up at call time (tests record the delay)
pace_sleep = asyncio.sleep
clock = time.monotonic

CROSSREF_HOST = "api.crossref.org"
CROSSREF_ATTEMPTS = 4  # a 429 means "wait your turn", so it is worth more than the single retry
# (requests started per second, requests open at once), from Crossref's published REST API limits.
# "list" is any search or filter on /works, "single" is one record by DOI. A contact email puts us in
# the polite pool.
CROSSREF_LIMITS = {
    ("public", "list"): (1, 1), ("public", "single"): (5, 1),
    ("polite", "list"): (3, 3), ("polite", "single"): (10, 3),
}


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


class _Lane:
    """A queue: at most `at_once` requests open, their starts at least 1/per_second apart."""

    def __init__(self, per_second: int, at_once: int):
        self.interval = 1.0 / per_second
        self.slots = asyncio.Semaphore(at_once)
        self.next_start = 0.0

    async def __aenter__(self) -> None:
        await self.slots.acquire()
        try:
            now = clock()
            start = max(now, self.next_start)
            self.next_start = start + self.interval
            if start > now:
                await pace_sleep(start - now)
        except BaseException:
            self.slots.release()
            raise

    async def __aexit__(self, *exc: object) -> None:
        self.slots.release()


# Per client, so every run sharing the server's client shares the queue.
_lanes: weakref.WeakKeyDictionary[httpx.AsyncClient, dict[tuple[str, str], _Lane]] = weakref.WeakKeyDictionary()


def _turn(client: httpx.AsyncClient, url: httpx.URL):
    if url.host != CROSSREF_HOST:
        return contextlib.nullcontext()
    key = ("polite" if contact_email() else "public",
           "list" if url.path.rstrip("/") == "/works" else "single")
    lanes = _lanes.setdefault(client, {})
    if key not in lanes:
        lanes[key] = _Lane(*CROSSREF_LIMITS[key])
    return lanes[key]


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
    target = httpx.URL(url)
    host = target.host
    reason = ""
    delay = RETRY_DELAY
    attempts = 2
    attempt = 0
    while attempt < attempts:
        if attempt:
            await retry_sleep(delay)
        attempt += 1
        try:
            async with _turn(client, target):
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
            if status == 429 and host == CROSSREF_HOST:
                attempts = CROSSREF_ATTEMPTS
                if delay == RETRY_DELAY:  # no Retry-After: back off further each time
                    delay = RETRY_DELAY * 2 ** (attempt - 1)
            continue
        raise UpstreamError(f"{host} answered HTTP {status}")
    log.warning("upstream failure: %s", reason)
    raise UpstreamError(reason)
