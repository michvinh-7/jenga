"""DOI input: find an open-access PDF for a DOI (via OpenAlex) and download it safely.

The PDF URL comes from OpenAlex's `best_oa_location` / `oa_locations`, which is
third-party-controlled data, so it is untrusted. `_safe_get` therefore only
follows http/https URLs on ports 80/443 without userinfo, resolves the host
and refuses any non-global address (private, loopback, link-local, site-local,
multicast, reserved, unspecified, incl. IPv4-mapped/6to4/Teredo/NAT64 forms)
before connecting and on every redirect hop (followed manually, at most 3).
Bodies are read raw (`Accept-Encoding: identity`; any Content-Encoding other
than identity is refused, so a compression bomb is never decompressed) under a
hard 20 MB cap on the raw bytes and a 30 s total timeout, and must start with
`%PDF-`.

DNS rebinding: the download uses a dedicated client (`make_pdf_client`) whose
connection pool uses `GuardedBackend`. At connect time it resolves the host
again, rejects any non-public answer and connects to the vetted IP literal, so
the address that was checked is the address that is dialled (TLS keeps using the
origin hostname for SNI and certificate checks). The remaining window is only
the policy-level check in `_check_url` versus the connect-time check, which
both use the same resolver. That client has no env proxies (`trust_env=False`;
a proxy would resolve the name itself), keeps no cookies and sends only the
generic `User-Agent: topple/0.1`, never the registry mailto.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import http.cookiejar
import logging
import socket
from collections.abc import Awaitable, Callable
from urllib.parse import quote

import httpcore
import httpx

from topple_pipeline.http import UpstreamError, get_json, openalex_params
from topple_pipeline.resolve import normalise_doi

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
    infos = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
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
        or addr.is_reserved or addr.is_unspecified or getattr(addr, "is_site_local", False)
    )


async def _vet(host: str, resolver: Resolver) -> list[str]:
    """The addresses `host` may be dialled at; raises _Refused unless every one is public."""
    try:
        addrs = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            addrs = [ipaddress.ip_address(a) for a in await resolver(host)]
        except (OSError, ValueError) as e:
            raise _Refused("unresolvable") from e
    if not addrs or not all(_public(a) for a in addrs):
        raise _Refused("non-public address")
    return [str(a) for a in addrs]


class GuardedBackend(httpcore.AsyncNetworkBackend):
    """Resolves at connect time, rejects non-public answers and dials the vetted IP literal."""

    def __init__(self, resolver: Resolver, inner: httpcore.AsyncNetworkBackend | None = None):
        self._resolver = resolver
        self._inner = inner or httpcore.AnyIOBackend()

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        try:
            ips = await _vet(host.rstrip(".").lower(), self._resolver)
        except _Refused as e:
            raise httpcore.ConnectError(f"blocked: {e}") from None
        last: Exception | None = None
        for ip in ips:
            try:
                return await self._inner.connect_tcp(ip, port, timeout=timeout, local_address=local_address,
                                                     socket_options=socket_options)
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as e:  # next vetted address
                last = e
        raise last or httpcore.ConnectError("no address")

    async def connect_unix_socket(self, path, timeout=None, socket_options=None):
        raise httpcore.ConnectError("unix sockets are not allowed")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


_EXC_MAP: list[tuple[type[Exception], type[httpx.HTTPError]]] = [  # most specific first
    (httpcore.ConnectTimeout, httpx.ConnectTimeout), (httpcore.ReadTimeout, httpx.ReadTimeout),
    (httpcore.WriteTimeout, httpx.WriteTimeout), (httpcore.PoolTimeout, httpx.PoolTimeout),
    (httpcore.TimeoutException, httpx.TimeoutException), (httpcore.ConnectError, httpx.ConnectError),
    (httpcore.ReadError, httpx.ReadError), (httpcore.WriteError, httpx.WriteError),
    (httpcore.NetworkError, httpx.NetworkError), (httpcore.UnsupportedProtocol, httpx.UnsupportedProtocol),
    (httpcore.LocalProtocolError, httpx.LocalProtocolError),
    (httpcore.RemoteProtocolError, httpx.RemoteProtocolError),
    (httpcore.ProtocolError, httpx.ProtocolError),
]


@contextlib.contextmanager
def _map_exceptions():
    try:
        yield
    except Exception as exc:
        for src, dst in _EXC_MAP:
            if isinstance(exc, src):
                raise dst(str(exc)) from exc
        raise


class _ResponseStream(httpx.AsyncByteStream):
    def __init__(self, inner):
        self._inner = inner

    async def __aiter__(self):
        with _map_exceptions():
            async for part in self._inner:
                yield part

    async def aclose(self) -> None:
        if hasattr(self._inner, "aclose"):
            await self._inner.aclose()


class GuardedTransport(httpx.AsyncBaseTransport):
    """An httpx transport whose only way to the network is a pool using GuardedBackend.
    Built on public httpx/httpcore API only, so it cannot silently fall back to an unguarded pool."""

    def __init__(self, resolver: Resolver, inner_backend: httpcore.AsyncNetworkBackend | None = None):
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=httpx.create_ssl_context(trust_env=False), max_connections=4,
            max_keepalive_connections=0, http2=False,
            network_backend=GuardedBackend(resolver, inner_backend),
        )

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        assert isinstance(request.stream, httpx.AsyncByteStream)
        req = httpcore.Request(
            method=request.method,
            url=httpcore.URL(scheme=request.url.raw_scheme, host=request.url.raw_host,
                             port=request.url.port, target=request.url.raw_path),
            headers=request.headers.raw, content=request.stream, extensions=request.extensions,
        )
        with _map_exceptions():
            resp = await self._pool.handle_async_request(req)
        return httpx.Response(status_code=resp.status, headers=resp.headers,
                              stream=_ResponseStream(resp.stream), extensions=resp.extensions)

    async def aclose(self) -> None:
        await self._pool.aclose()


def make_pdf_client(resolver: Resolver | None = None,
                    inner_backend: httpcore.AsyncNetworkBackend | None = None) -> httpx.AsyncClient:
    """A dedicated client for third-party PDF hosts: pinned vetted addresses, no env proxies,
    no cookies, no automatic redirects, identity encoding, generic User-Agent."""
    client = httpx.AsyncClient(
        transport=GuardedTransport(resolver or default_resolver, inner_backend), trust_env=False,
        follow_redirects=False, timeout=15.0,
        headers={"User-Agent": "topple/0.1", "Accept-Encoding": "identity"},
    )
    client.cookies.jar.set_policy(http.cookiejar.DefaultCookiePolicy(allowed_domains=[]))
    return client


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
    await _vet(host, resolver)


async def _fetch(client: httpx.AsyncClient, url: str, resolver: Resolver, max_bytes: int,
                 max_redirects: int) -> bytes:
    current = httpx.URL(url)
    for hop in range(max_redirects + 1):
        await _check_url(current, resolver)
        async with client.stream("GET", current, follow_redirects=False,
                                 headers={"Accept": "application/pdf", "Accept-Encoding": "identity"}) as resp:
            if resp.status_code in REDIRECTS:
                loc = resp.headers.get("location")
                if not loc or hop == max_redirects:
                    raise _Refused("redirect")
                current = current.join(loc)
                continue
            if resp.status_code != 200:
                raise _Refused(f"status {resp.status_code}")
            encoding = resp.headers.get("content-encoding", "").strip().lower()
            if encoding and encoding != "identity":  # never decompress third-party bodies
                raise _Refused("content-encoding")
            ctype = resp.headers.get("content-type", "").lower()
            if "pdf" not in ctype and "octet-stream" not in ctype:
                raise _Refused("content-type")
            declared = resp.headers.get("content-length", "")
            if declared.isdigit() and int(declared) > max_bytes:
                raise _Refused("declared size")
            buf = bytearray()
            async for chunk in resp.aiter_raw():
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


async def fetch_open_pdf(client: httpx.AsyncClient, doi: str, *, resolver: Resolver | None = None,
                         pdf_client: httpx.AsyncClient | None = None) -> bytes:
    """`client` talks to the registry; the PDF download uses `pdf_client` (tests) or a dedicated pinned one."""
    norm = normalise_doi(doi)
    if norm is None or any(seg in (".", "..") for seg in norm.split("/")):
        raise DoiInputError(NOT_A_DOI)
    try:
        work = await get_json(client, OPENALEX_WORK + quote(norm, safe="/()"), openalex_params(), json_404=True)
    except (UpstreamError, httpx.HTTPError):
        raise DoiInputError(REGISTRY_DOWN) from None
    if work is None:
        raise DoiInputError(NOT_FOUND)
    url = _pdf_url(work)
    if url is None:
        raise DoiInputError(NO_OA)
    if pdf_client is not None:
        return await _safe_get(pdf_client, url, resolver=resolver)
    dedicated = make_pdf_client(resolver)
    try:
        return await _safe_get(dedicated, url, resolver=resolver)
    finally:
        await dedicated.aclose()
