"""P38 (no compressed bodies), registry edge cases and P40 (pinned connections)."""

import httpcore
import httpx
import pytest

from jenga_pipeline import http
from jenga_pipeline.doi_input import (
    DoiInputError, GuardedBackend, _check_url, _safe_get, fetch_open_pdf, make_pdf_client,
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


async def test_pdf_client_blocks_rebinding_end_to_end_without_a_socket():
    answers = iter([["93.184.216.34"], ["10.0.0.9"]])

    async def rebinding(host):
        return next(answers)

    c = make_pdf_client(rebinding)
    try:
        with pytest.raises(DoiInputError) as e:
            await _safe_get(c, "http://rebind.example/x.pdf", resolver=rebinding)
        assert str(e.value) == FETCH_FAILED
    finally:
        await c.aclose()


async def test_pdf_client_settings():
    c = make_pdf_client(resolver)
    try:
        assert c.headers["user-agent"] == "jenga/0.1" and c.headers["accept-encoding"] == "identity"
        assert c.follow_redirects is False and c.trust_env is False
    finally:
        await c.aclose()
