import httpx
import pytest

from topple_pipeline import http
from topple_pipeline.config import get_settings
from topple_pipeline.http import UpstreamError, get_json, make_client, polite_params


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(http, "RETRY_DELAY", 0)
    monkeypatch.delenv("CONTACT_EMAIL", raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def client_for(handler):
    return make_client(httpx.MockTransport(handler))


async def test_200_returns_dict():
    c = client_for(lambda r: httpx.Response(200, json={"a": 1}))
    assert await get_json(c, "https://x.test/w") == {"a": 1}


async def test_params_sent():
    seen = []

    def h(r):
        seen.append(r.url.query)
        return httpx.Response(200, json={})

    await get_json(client_for(h), "https://x.test/w", {"q": "1"})
    assert seen == [b"q=1"]


async def test_404_is_none():
    c = client_for(lambda r: httpx.Response(404))
    assert await get_json(c, "https://x.test/w") is None


@pytest.mark.parametrize("status", [503, 429])
async def test_one_retry_then_ok(status):
    calls = []

    def h(r):
        calls.append(1)
        return httpx.Response(status) if len(calls) == 1 else httpx.Response(200, json={"ok": True})

    assert await get_json(client_for(h), "https://x.test/w") == {"ok": True}
    assert len(calls) == 2


async def test_503_twice_raises():
    calls = []

    def h(r):
        calls.append(1)
        return httpx.Response(503)

    with pytest.raises(UpstreamError):
        await get_json(client_for(h), "https://x.test/w?key=SECRET")
    assert len(calls) == 2


async def test_timeout_retried_then_raises():
    calls = []

    def h(r):
        calls.append(1)
        raise httpx.ReadTimeout("slow")

    with pytest.raises(UpstreamError) as e:
        await get_json(client_for(h), "https://x.test/w?key=SECRET")
    assert len(calls) == 2
    assert "SECRET" not in str(e.value)


async def test_connect_error_raises():
    def h(r):
        raise httpx.ConnectError("no")

    with pytest.raises(UpstreamError):
        await get_json(client_for(h), "https://x.test/w")


async def test_400_no_retry():
    calls = []

    def h(r):
        calls.append(1)
        return httpx.Response(400)

    with pytest.raises(UpstreamError):
        await get_json(client_for(h), "https://x.test/w")
    assert len(calls) == 1


async def test_non_json_200_raises():
    c = client_for(lambda r: httpx.Response(200, text="<html>"))
    with pytest.raises(UpstreamError):
        await get_json(c, "https://x.test/w")


async def test_user_agent_and_mailto(monkeypatch):
    monkeypatch.setenv("CONTACT_EMAIL", "me@example.org")
    get_settings.cache_clear()
    seen = []

    def h(r):
        seen.append(r.headers["user-agent"])
        return httpx.Response(200, json={})

    c = client_for(h)
    await get_json(c, "https://x.test/w")
    assert seen == ["topple/0.1 (mailto:me@example.org)"]
    assert polite_params({"q": "1"}) == {"q": "1", "mailto": "me@example.org"}
    assert c.timeout.read == 15.0


async def test_no_email():
    seen = []

    def h(r):
        seen.append(r.headers["user-agent"])
        return httpx.Response(200, json={})

    await get_json(client_for(h), "https://x.test/w")
    assert seen == ["topple/0.1"]
    assert polite_params({"q": "1"}) == {"q": "1"}
    assert polite_params() == {}


@pytest.fixture
def slept(monkeypatch):
    out: list[float] = []

    async def fake_sleep(seconds):
        out.append(seconds)

    monkeypatch.setattr(http, "retry_sleep", fake_sleep)
    monkeypatch.setattr(http, "RETRY_DELAY", 0.25)
    return out


@pytest.mark.parametrize("status,header,delay", [
    (429, "7", 7.0), (503, "2.5", 2.5), (503, "120", 30.0), (429, "0", 0.0),
    (429, "Wed, 21 Oct 2026 07:28:00 GMT", 0.25), (429, "soon", 0.25), (429, "-3", 0.25), (429, "nan", 0.25),
    (500, "5", 0.25), (502, None, 0.25),
])
async def test_retry_after_is_honoured_on_429_and_503(slept, status, header, delay):
    calls = []

    def h(r):
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(status, headers={"Retry-After": header} if header else {})
        return httpx.Response(200, json={"ok": True})

    assert await get_json(client_for(h), "https://x.test/w") == {"ok": True}
    assert len(calls) == 2 and slept == [delay]


async def test_retry_after_still_means_one_retry(slept):
    calls = []

    def h(r):
        calls.append(1)
        return httpx.Response(429, headers={"Retry-After": "3"})

    with pytest.raises(UpstreamError):
        await get_json(client_for(h), "https://x.test/w")
    assert len(calls) == 2 and slept == [3.0]


def test_openalex_params_adds_api_key_only_when_set(monkeypatch):
    monkeypatch.setenv("OPENALEX_API_KEY", "k123")
    get_settings.cache_clear()
    assert http.openalex_params({"q": "1"}) == {"q": "1", "api_key": "k123"}
    monkeypatch.delenv("OPENALEX_API_KEY")
    get_settings.cache_clear()
    assert "api_key" not in http.openalex_params({"q": "1"})
