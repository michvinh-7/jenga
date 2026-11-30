"""P38 (no compressed bodies), registry edge cases and P40 (pinned connections)."""

import httpcore
import httpx
import pytest

from topple_pipeline import http
from topple_pipeline.doi_input import (
    DoiInputError, GuardedBackend, GuardedTransport, _check_url, _safe_get, fetch_open_pdf, make_pdf_client,
)

from test_doi_input import (
    DOI, FETCH_FAILED, PDF, PUB, REGISTRY_DOWN, Server, fetch, raw_resp, resolver,
)


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(http, "RETRY_DELAY", 0)


def counting_body(chunks):
    seen = []

    async def gen():
        for c in chunks:
            seen.append(len(c))
            yield c

    return gen(), seen


# ---------------------------------------------------------------- P38

@pytest.mark.parametrize("enc", ["gzip", "gzip, gzip", "br", "deflate", "zstd", "identity, gzip"])
async def test_compressed_response_refused_without_reading_or_decoding(monkeypatch, enc):
    body, seen = counting_body([b"\x1f\x8b" + b"\0" * 100] * 50)

    async def no_decode(self, *a, **k):
        raise AssertionError("aiter_bytes would decompress")
        yield b""

    monkeypatch.setattr(httpx.Response, "aiter_bytes", no_decode)
    s = Server(files={f"http://{PUB}/p.pdf": lambda r: httpx.Response(
        200, content=body, headers={"content-type": "application/pdf", "content-encoding": enc})})
    with pytest.raises(DoiInputError) as e:
        await _safe_get(s.client(), f"http://{PUB}/p.pdf", resolver=resolver)
    assert str(e.value) == FETCH_FAILED
    assert seen == []  # the body was never touched


async def test_identity_encoding_accepted_and_requested():
    s = Server(files={f"http://{PUB}/p.pdf": raw_resp(
        PDF, {"content-type": "application/pdf", "content-encoding": "identity"})})
    seen = []
    inner = s.handle
    s.handle = lambda r: (seen.append(r.headers.get("accept-encoding")), inner(r))[1]
    assert await _safe_get(s.client(), f"http://{PUB}/p.pdf", resolver=resolver) == PDF
    assert seen == ["identity"]


async def test_cap_applies_to_raw_bytes_and_stops_reading():
    body, seen = counting_body([b"%PDF-"] + [b"x" * 1000] * 50)
    s = Server(files={f"http://{PUB}/p.pdf": lambda r: httpx.Response(
        200, content=body, headers={"content-type": "application/pdf"})})
    with pytest.raises(DoiInputError):
        await _safe_get(s.client(), f"http://{PUB}/p.pdf", resolver=resolver, max_bytes=3000)
    assert len(seen) < 51


# ---------------------------------------------------------------- registry edge cases

async def test_registry_decoding_error_is_an_outage():
    s = Server(work=raw_resp(b"not gzip", {"content-encoding": "gzip"}))
    with pytest.raises(DoiInputError) as e:
        await fetch(s, DOI)
    assert str(e.value) == REGISTRY_DOWN


async def test_registry_non_json_404_is_an_outage_not_a_not_found():
    s = Server()
    inner = s.handle
    s.handle = lambda r: (httpx.Response(404, text="<html>proxy</html>") if r.url.host == "api.openalex.org"
                          else inner(r))
    with pytest.raises(DoiInputError) as e:
        await fetch(s, DOI)
    assert str(e.value) == REGISTRY_DOWN


@pytest.mark.parametrize("doi", ["10.1234/../x", "10.1234/./x", "10.1234/%2e%2e/x"])
async def test_dot_segments_rejected_before_any_request(doi):
    s = Server()
    with pytest.raises(DoiInputError, match="doesn't look like a DOI"):
        await fetch(s, doi)
    assert s.requests == []


async def test_site_local_ipv6_refused():
    s = Server()
    with pytest.raises(DoiInputError):
        await _safe_get(s.client(), "http://[fec0::1]/x", resolver=resolver)
    assert s.requests == []


async def test_registry_uses_client_and_pdf_uses_pdf_client():
    reg, pdf = Server(), Server()
    out = await fetch_open_pdf(reg.client(), DOI, resolver=resolver, pdf_client=pdf.client())
    assert out == PDF
    assert reg.hosts() == ["api.openalex.org"] and pdf.hosts() == [PUB]


# ---------------------------------------------------------------- P40

class FakeBackend:
    def __init__(self):
        self.connected = []

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        self.connected.append((host, port))
        return object()

    async def sleep(self, seconds):
        pass


async def test_guarded_backend_connects_to_the_vetted_ip_not_the_name():
    inner = FakeBackend()
    await GuardedBackend(resolver, inner).connect_tcp("good.example", 443)
    assert inner.connected == [("93.184.216.34", 443)]


async def test_guarded_backend_refuses_a_name_that_rebinds_to_loopback():
    answers = iter([["93.184.216.34"], ["127.0.0.1"]])

    async def rebinding(host):
        return next(answers)

    inner = FakeBackend()
    await _check_url(httpx.URL("http://rebind.example/x"), rebinding)  # first look: public
    with pytest.raises(httpcore.ConnectError):
        await GuardedBackend(rebinding, inner).connect_tcp("rebind.example", 80)  # second look: loopback
    assert inner.connected == []


@pytest.mark.parametrize("host", ["mixed.example", "priv.example", "empty.example", "127.0.0.1", "::1"])
async def test_guarded_backend_refuses_non_public(host):
    inner = FakeBackend()
    with pytest.raises(httpcore.ConnectError):
        await GuardedBackend(resolver, inner).connect_tcp(host, 80)
    assert inner.connected == []


async def test_guarded_backend_allows_public_ip_literal():
    inner = FakeBackend()
    await GuardedBackend(resolver, inner).connect_tcp(PUB, 80)
    assert inner.connected == [(PUB, 80)]


class RefusingBackend(FakeBackend):
    """Records what is dialled, then fails like a refused connection (so no request ever goes out)."""

    def __init__(self, fail=httpcore.ConnectError):
        super().__init__()
        self.fail = fail

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        self.connected.append((host, port))
        raise self.fail("fake inner backend")


async def test_guard_is_in_the_request_path_and_dials_the_ip_literal():
    calls = []

    async def counting(host):
        calls.append(host)
        return ["93.184.216.34"]

    inner = RefusingBackend()
    c = make_pdf_client(counting, inner_backend=inner)
    try:
        with pytest.raises(DoiInputError):  # the fake inner refuses, so the request ends here
            await _safe_get(c, "http://some.example/x.pdf", resolver=counting)
    finally:
        await c.aclose()
    assert inner.connected == [("93.184.216.34", 80)]  # the IP literal, never the hostname
    assert calls == ["some.example", "some.example"]  # once for the URL check, once at connect time


async def test_rebind_between_check_and_connect_dials_nothing():
    answers = iter([["93.184.216.34"], ["10.0.0.9"]])
    calls = []

    async def rebinding(host):
        calls.append(host)
        return next(answers)

    inner = RefusingBackend()
    c = make_pdf_client(rebinding, inner_backend=inner)
    try:
        with pytest.raises(DoiInputError) as e:
            await _safe_get(c, "http://rebind.example/x.pdf", resolver=rebinding)
        assert str(e.value) == FETCH_FAILED
    finally:
        await c.aclose()
    assert inner.connected == [] and len(calls) == 2  # the second, connect-time answer was refused


@pytest.mark.parametrize("name", ["mixed.example", "mapped.example", "empty.example"])
async def test_unvettable_names_never_reach_the_inner_backend(name):
    inner = RefusingBackend()
    c = make_pdf_client(resolver, inner_backend=inner)
    try:
        with pytest.raises(DoiInputError):
            await _safe_get(c, f"http://{name}/x.pdf", resolver=resolver)
    finally:
        await c.aclose()
    assert inner.connected == []


async def test_guarded_backend_falls_back_to_the_next_vetted_address_on_timeout():
    async def two(host):
        return ["93.184.216.34", "93.184.216.35"]

    class FlakyBackend(FakeBackend):
        async def connect_tcp(self, host, port, **k):
            self.connected.append((host, port))
            if len(self.connected) == 1:
                raise httpcore.ConnectTimeout("slow")
            return object()

    inner = FlakyBackend()
    await GuardedBackend(two, inner).connect_tcp("two.example", 80)
    assert inner.connected == [("93.184.216.34", 80), ("93.184.216.35", 80)]


async def test_pdf_client_settings():
    c = make_pdf_client(resolver)
    try:
        assert c.headers["user-agent"] == "topple/0.1" and c.headers["accept-encoding"] == "identity"
        assert c.follow_redirects is False and c.trust_env is False
        assert isinstance(c._transport, GuardedTransport)
    finally:
        await c.aclose()
