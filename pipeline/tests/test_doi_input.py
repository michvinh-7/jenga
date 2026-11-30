import asyncio

import httpx
import pytest

from topple_pipeline import config, http
from topple_pipeline.doi_input import DoiInputError, _safe_get, fetch_open_pdf

DOI = "10.1234/abc"
PUB = "93.184.216.34"
PDF = b"%PDF-1.7\n" + b"x" * 100
FETCH_FAILED = "The open-access PDF could not be fetched — upload the PDF instead"
NO_OA = "No open-access PDF found for this DOI — upload the PDF instead"
REGISTRY_DOWN = "Couldn't reach the registry — try again"


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(http, "RETRY_DELAY", 0)


async def resolver(host):
    return {"good.example": ["93.184.216.34"], "mixed.example": ["93.184.216.34", "10.1.2.3"],
            "priv.example": ["192.168.0.4"], "v6.example": ["2606:2800:220:1:248:1893:25c8:1946"],
            "mapped.example": ["::ffff:127.0.0.1"], "empty.example": [],
            "localhost": ["127.0.0.1"]}.get(host, ["93.184.216.34"])


class Server:
    """OpenAlex + a third-party host behind one transport; records every request."""

    def __init__(self, work=None, openalex_status=200, files=None):
        self.work = work if work is not None else {"best_oa_location": {"pdf_url": f"http://{PUB}/p.pdf"}}
        self.openalex_status = openalex_status
        self.files = files or {}
        self.requests: list[httpx.URL] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request.url)
        if request.url.host == "api.openalex.org":
            if self.openalex_status == 404:
                return httpx.Response(404, json={"error": "Not Found"})
            if self.openalex_status != 200:
                return httpx.Response(self.openalex_status)
            return self.work if isinstance(self.work, httpx.Response) else httpx.Response(200, json=self.work)
        r = self.files.get(str(request.url))
        if callable(r):
            return r(request)
        return r if r is not None else pdf_resp()

    def client(self):
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handle))

    def hosts(self):
        return [u.host for u in self.requests]


async def fetch(server, doi):
    """fetch_open_pdf with both the registry and the PDF download going through the fake server."""
    return await fetch_open_pdf(server.client(), doi, resolver=resolver, pdf_client=server.client())


def raw_resp(body: bytes, headers: dict) -> httpx.Response:
    """A response whose body is still a stream (aiter_raw works; content= would pre-read it)."""
    return httpx.Response(200, headers=headers, stream=httpx.ByteStream(body))


def pdf_resp(body=PDF, ctype="application/pdf"):
    return raw_resp(body, {"content-type": ctype})


def redirect(to, status=302):
    return httpx.Response(status, headers={"location": to})


async def test_open_pdf_found():
    s = Server()
    assert await fetch(s, "https://doi.org/10.1234/ABC.") == PDF
    assert str(s.requests[0]).lower().startswith("https://api.openalex.org/works/doi:10.1234/abc")


async def test_pdf_host_gets_no_politeness_params(monkeypatch):
    monkeypatch.setenv("CONTACT_EMAIL", "a@b.org")
    config.get_settings.cache_clear()
    try:
        s = Server()
        await fetch(s, DOI)
        assert "mailto" in str(s.requests[0]) and s.requests[1].query == b""
    finally:
        monkeypatch.undo()
        config.get_settings.cache_clear()


async def test_no_oa_location_message():
    for work in ({}, {"best_oa_location": None, "oa_locations": []},
                 {"best_oa_location": {"pdf_url": None}, "oa_locations": [{"pdf_url": ""}, {"pdf_url": 5}, "x"]}):
        with pytest.raises(DoiInputError) as e:
            await fetch(Server(work), DOI)
        assert str(e.value) == NO_OA


async def test_openalex_404_is_not_found():
    with pytest.raises(DoiInputError, match="This DOI wasn't found"):
        await fetch(Server(openalex_status=404), DOI)


async def test_openalex_outage_is_not_not_found():
    with pytest.raises(DoiInputError) as e:
        await fetch(Server(openalex_status=503), DOI)
    assert str(e.value) == REGISTRY_DOWN


async def test_openalex_non_dict_is_outage():
    s = Server(work=httpx.Response(200, json=[1, 2]))
    with pytest.raises(DoiInputError) as e:
        await fetch(s, DOI)
    assert str(e.value) == REGISTRY_DOWN


async def test_falls_back_to_oa_locations():
    work = {"best_oa_location": None, "oa_locations": [{"pdf_url": None}, {"pdf_url": f"http://{PUB}/q.pdf"}]}
    s = Server(work)
    assert await fetch(s, DOI) == PDF
    assert s.requests[-1].path == "/q.pdf"


async def test_html_with_pdf_content_type_is_refused():
    s = Server(files={f"http://{PUB}/p.pdf": pdf_resp(b"<html>nope</html>")})
    with pytest.raises(DoiInputError) as e:
        await fetch(s, DOI)
    assert str(e.value) == FETCH_FAILED


async def test_octet_stream_accepted_only_with_magic():
    s = Server(files={f"http://{PUB}/p.pdf": pdf_resp(PDF, "application/octet-stream")})
    assert await fetch(s, DOI) == PDF
    s = Server(files={f"http://{PUB}/p.pdf": pdf_resp(b"nope", "application/octet-stream")})
    with pytest.raises(DoiInputError):
        await fetch(s, DOI)
    s = Server(files={f"http://{PUB}/p.pdf": pdf_resp(PDF, "text/html")})
    with pytest.raises(DoiInputError):
        await fetch(s, DOI)


async def test_non_200_is_refused():
    s = Server(files={f"http://{PUB}/p.pdf": httpx.Response(404)})
    with pytest.raises(DoiInputError, match="could not be fetched"):
        await fetch(s, DOI)


async def test_oversize_aborts_early():
    sent = 0

    async def body():
        nonlocal sent
        yield b"%PDF-"
        for _ in range(21):
            sent += 1
            yield b"x" * (1024 * 1024)

    s = Server(files={f"http://{PUB}/p.pdf": lambda r: httpx.Response(
        200, content=body(), headers={"content-type": "application/pdf"})})
    with pytest.raises(DoiInputError) as e:
        await _safe_get(s.client(), f"http://{PUB}/p.pdf", resolver=resolver)
    assert str(e.value) == FETCH_FAILED
    assert sent < 21


async def test_exactly_max_bytes_ok_and_over_refused():
    s = Server(files={f"http://{PUB}/p.pdf": lambda r: pdf_resp(b"%PDF-" + b"x" * 95)})
    assert len(await _safe_get(s.client(), f"http://{PUB}/p.pdf", resolver=resolver, max_bytes=100)) == 100
    with pytest.raises(DoiInputError):
        await _safe_get(s.client(), f"http://{PUB}/p.pdf", resolver=resolver, max_bytes=99)


async def test_total_timeout():
    async def slow():
        yield b"%PDF-"
        await asyncio.sleep(5)
        yield b"x"

    s = Server(files={f"http://{PUB}/p.pdf": lambda r: httpx.Response(
        200, content=slow(), headers={"content-type": "application/pdf"})})
    with pytest.raises(DoiInputError):
        await _safe_get(s.client(), f"http://{PUB}/p.pdf", resolver=resolver, total_timeout=0.1)


async def test_redirect_chain_of_three_ok_four_refused():
    def chain(n):
        files = {f"http://{PUB}/r{i}": redirect(f"/r{i + 1}") for i in range(n)}
        files[f"http://{PUB}/r{n}"] = pdf_resp()
        return Server(files=files)

    assert await _safe_get(chain(3).client(), f"http://{PUB}/r0", resolver=resolver) == PDF
    s = chain(4)
    with pytest.raises(DoiInputError) as e:
        await _safe_get(s.client(), f"http://{PUB}/r0", resolver=resolver)
    assert str(e.value) == FETCH_FAILED
    assert len(s.requests) == 4


async def test_redirect_without_location_is_refused():
    s = Server(files={f"http://{PUB}/p.pdf": httpx.Response(302)})
    with pytest.raises(DoiInputError):
        await _safe_get(s.client(), f"http://{PUB}/p.pdf", resolver=resolver)


BAD = [
    "http://127.0.0.1/x.pdf", "http://169.254.169.254/latest/meta-data", "http://[::1]/", "http://localhost/",
    "http://10.0.0.5/x", "http://[::ffff:127.0.0.1]/", "http://priv.example/x", "http://mixed.example/x",
    "http://mapped.example/x", "http://empty.example/x", "http://0.0.0.0/", "http://224.0.0.1/",
    "http://[64:ff9b::7f00:1]/", "http://[2002:7f00:1::]/", "http://[::]/", "http://192.168.1.1/",
    "http://100.64.0.1/", "http://[fe80::1]/", "http://[fc00::1]/",
    "file:///etc/passwd", "ftp://good.example/x.pdf", "gopher://good.example/",
    "http://good.example:8080/x", "http://good.example:22/x", "https://good.example:8443/x",
    "http://user:pw@good.example/x", "http://user@good.example/x",
]


@pytest.mark.parametrize("target", BAD)
async def test_redirect_to_bad_target_refused_without_request(target):
    s = Server(files={f"http://{PUB}/p.pdf": redirect(target)})
    with pytest.raises(DoiInputError) as e:
        await _safe_get(s.client(), f"http://{PUB}/p.pdf", resolver=resolver)
    assert str(e.value) == FETCH_FAILED
    assert s.hosts() == [PUB]  # only the first hop was ever requested


@pytest.mark.parametrize("target", BAD + ["http:///nohost", "relative/path.pdf"])
async def test_first_hop_bad_url_refused_without_request(target):
    s = Server()
    with pytest.raises(DoiInputError) as e:
        await _safe_get(s.client(), target, resolver=resolver)
    assert str(e.value) == FETCH_FAILED
    assert s.requests == []


async def test_bad_url_from_openalex_is_refused_via_fetch_open_pdf():
    s = Server({"best_oa_location": {"pdf_url": "http://169.254.169.254/x.pdf"}})
    with pytest.raises(DoiInputError) as e:
        await fetch(s, DOI)
    assert str(e.value) == FETCH_FAILED and "169" not in str(e.value)
    assert s.hosts() == ["api.openalex.org"]


async def test_public_hostnames_https_and_relative_redirects_ok():
    s = Server(files={"https://good.example/a": redirect("//v6.example/b"),
                      "https://v6.example/b": redirect("c.pdf"),
                      "https://v6.example/c.pdf": pdf_resp()})
    assert await _safe_get(s.client(), "https://good.example/a", resolver=resolver) == PDF
