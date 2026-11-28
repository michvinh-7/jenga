"""Shared HTTP helper for the registry clients (OpenAlex, Crossref, PubMed)."""

from __future__ import annotations

import asyncio
import logging

import httpx

from jenga_pipeline.config import get_settings

log = logging.getLogger(__name__)

RETRY_DELAY = 1.0  # seconds; read at call time so tests can zero it


class UpstreamError(Exception):
    """A registry could not be reached or answered badly."""


def make_client(transport: httpx.AsyncBaseTransport | None = None) -> httpx.AsyncClient:
    email = get_settings().contact_email
    ua = f"jenga/0.1 (mailto:{email})" if email else "jenga/0.1"
    return httpx.AsyncClient(timeout=15.0, headers={"User-Agent": ua}, transport=transport)


def polite_params(params: dict | None = None) -> dict:
    """Params plus `mailto` (Crossref/OpenAlex polite pool) when a contact email is set."""
    out = dict(params or {})
    email = get_settings().contact_email
    if email:
        out["mailto"] = email
    return out


async def get_json(client: httpx.AsyncClient, url: str, params: dict | None = None, *,
                   json_404: bool = False) -> dict | None:
    """None on 404. With json_404, a 404 whose body is not JSON (a proxy page) is an UpstreamError instead."""
    # Messages name only the host: the URL may carry query secrets.
    host = httpx.URL(url).host
    reason = ""
    for attempt in range(2):
        if attempt:
            await asyncio.sleep(RETRY_DELAY)
        try:
            resp = await client.get(url, params=params)
        except httpx.TimeoutException:
            reason = f"{host} timed out"
            continue
        except httpx.TransportError:
            reason = f"could not connect to {host}"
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
            continue
        raise UpstreamError(f"{host} answered HTTP {status}")
    log.warning("upstream failure: %s", reason)
    raise UpstreamError(reason)
