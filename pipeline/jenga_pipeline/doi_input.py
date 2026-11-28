"""DOI input: find an open-access PDF for a DOI (via OpenAlex) and download it safely.

The PDF URL comes from OpenAlex's `best_oa_location` / `oa_locations`, which is
third-party-controlled data, so it is untrusted. `_safe_get` therefore only
follows http/https URLs on ports 80/443 without userinfo, resolves the host
and refuses any non-global address (private, loopback, link-local, multicast,
reserved, unspecified, incl. IPv4-mapped/6to4/Teredo/NAT64 forms) before
connecting and on every redirect hop (followed manually, at most 3), streams
the body under a hard size cap and a total timeout, and requires the `%PDF-`
magic. Only the client's default User-Agent goes to the third-party host, never
the registry `mailto`.

Residual risk: DNS rebinding. We resolve and check the host, then httpx resolves
it again to connect; a hostile DNS server could answer differently the second
time. Closing that gap needs connecting to the vetted IP directly (custom
transport); it is not done here. The size cap, the 30 s timeout, the PDF magic
check and the fact that the body is never echoed to the user bound what such a
request could leak.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
from collections.abc import Awaitable, Callable
from urllib.parse import quote

import httpx

from jenga_pipeline.http import UpstreamError, get_json, polite_params
from jenga_pipeline.resolve import normalise_doi

log = logging.getLogger(__name__)

OPENALEX_WORK = "https://api.openalex.org/works/doi:"
MAX_PDF_BYTES = 20 * 1024 * 1024
NOT_A_DOI = "That doesn't look like a DOI"
NOT_FOUND = "This DOI wasn't found"
REGISTRY_DOWN = "Couldn't reach the registry — try again"
NO_OA = "No open-access PDF found for this DOI — upload the PDF instead"
FETCH_FAILED = "The open-access PDF could not be fetched — upload the PDF instead"
REDIRECTS = (301, 302, 303, 307, 308)

Resolver = Callable[[str], Awaitable[list[str]]]


class DoiInputError(Exception):
    """A user-readable reason the DOI could not be turned into a PDF."""


class _Refused(Exception):
    """Internal: a URL or response violated the fetch policy (the reason is for the log only)."""


async def default_resolver(host: str) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, None, type=1)  # SOCK_STREAM
    return [str(i[4][0]).split("%", 1)[0] for i in infos]


def _public(addr: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(addr, ipaddress.IPv6Address):
        embedded = [addr.ipv4_mapped, addr.sixtofour]
        if addr.teredo:
            embedded.extend(addr.teredo)
        if addr in ipaddress.ip_network("64:ff9b::/96"):  # NAT64: low 32 bits are an IPv4 address
            embedded.append(ipaddress.IPv4Address(addr.packed[-4:]))
        if any(e is not None and not _public(e) for e in embedded):
            return False
    return bool(addr.is_global) and not (
        addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_multicast
        or addr.is_reserved or addr.is_unspecified
    )


async def _check_url(url: httpx.URL, resolver: Resolver) -> None:
    if url.scheme not in ("http", "https"):
        raise _Refused("scheme")
    if url.userinfo:
        raise _Refused("userinfo")
    if url.port not in (None, 80, 443):
        raise _Refused("port")
    host = url.host.rstrip(".").lower()
    if not host or host == "localhost" or host.endswith(".localhost"):
        raise _Refused("host")
    try:
        addrs = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            addrs = [ipaddress.ip_address(a) for a in await resolver(host)]
        except (OSError, ValueError) as e:
            raise _Refused("unresolvable") from e
    if not addrs or not all(_public(a) for a in addrs):
        raise _Refused("non-public address")


async def _fetch(client: httpx.AsyncClient, url: str, resolver: Resolver, max_bytes: int,
                 max_redirects: int) -> bytes:
    current = httpx.URL(url)
    for hop in range(max_redirects + 1):
        await _check_url(current, resolver)
        async with client.stream("GET", current, follow_redirects=False,
                                 headers={"Accept": "application/pdf"}) as resp:
            if resp.status_code in REDIRECTS:
                loc = resp.headers.get("location")
                if not loc or hop == max_redirects:
                    raise _Refused("redirect")
                current = current.join(loc)
                continue
            if resp.status_code != 200:
                raise _Refused(f"status {resp.status_code}")
            ctype = resp.headers.get("content-type", "").lower()
            if "pdf" not in ctype and "octet-stream" not in ctype:
                raise _Refused("content-type")
            declared = resp.headers.get("content-length", "")
            if declared.isdigit() and int(declared) > max_bytes:
                raise _Refused("declared size")
            buf = bytearray()
            async for chunk in resp.aiter_bytes():
                buf += chunk
                if len(buf) > max_bytes:
                    raise _Refused("size")
            if not buf.startswith(b"%PDF-"):
                raise _Refused("magic")
            return bytes(buf)
    raise _Refused("redirect")  # pragma: no cover


async def _safe_get(client: httpx.AsyncClient, url: str, *, resolver: Resolver | None = None,
                    max_bytes: int = MAX_PDF_BYTES, max_redirects: int = 3,
                    total_timeout: float = 30.0) -> bytes:
    resolver = resolver or default_resolver
    try:
        async with asyncio.timeout(total_timeout):
            return await _fetch(client, url, resolver, max_bytes, max_redirects)
    except (_Refused, TimeoutError, httpx.HTTPError, httpx.InvalidURL, ValueError) as e:
        # never log the URL (third-party data, may carry credentials): type and policy reason only
        log.warning("open-access PDF fetch failed: %s %s", type(e).__name__, e if isinstance(e, _Refused) else "")
        raise DoiInputError(FETCH_FAILED) from None


def _pdf_url(work: dict) -> str | None:
    best = work.get("best_oa_location")
    if isinstance(best, dict) and isinstance(best.get("pdf_url"), str) and best["pdf_url"]:
        return best["pdf_url"]
    locs = work.get("oa_locations")
    for loc in locs if isinstance(locs, list) else []:
        if isinstance(loc, dict) and isinstance(loc.get("pdf_url"), str) and loc["pdf_url"]:
            return loc["pdf_url"]
    return None


async def fetch_open_pdf(client: httpx.AsyncClient, doi: str, *, resolver: Resolver | None = None) -> bytes:
    norm = normalise_doi(doi)
    if norm is None:
        raise DoiInputError(NOT_A_DOI)
    try:
        work = await get_json(client, OPENALEX_WORK + quote(norm, safe="/()"), polite_params())
    except UpstreamError:
        raise DoiInputError(REGISTRY_DOWN) from None
    if work is None:
        raise DoiInputError(NOT_FOUND)
    url = _pdf_url(work)
    if url is None:
        raise DoiInputError(NO_OA)
    return await _safe_get(client, url, resolver=resolver)
