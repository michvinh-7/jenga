"""Crossref answers 429 when asked too much at once, so we queue for it (limits: crossref.org REST API docs)."""
import asyncio

import httpx
import pytest

from topple_pipeline import http
from topple_pipeline.config import get_settings
from topple_pipeline.http import UpstreamError, get_json

LIST = "https://api.crossref.org/works"
ONE = "https://api.crossref.org/works/10.1/abc"
_yield = asyncio.sleep


class Clock:
    def __init__(self):
        self.now = 100.0

    async def sleep(self, seconds):
        until = self.now + seconds
        await _yield(0)
        self.now = max(self.now, until)


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(http, "clock", lambda: c.now)
    monkeypatch.setattr(http, "pace_sleep", c.sleep)
    monkeypatch.setattr(http, "retry_sleep", c.sleep)
    monkeypatch.setattr(http, "RETRY_DELAY", 1.0)
    return c


@pytest.fixture(params=["", "team@example.org"], ids=["public", "polite"])
def email(request, monkeypatch):
    monkeypatch.setenv("CONTACT_EMAIL", request.param)
    get_settings.cache_clear()
    yield request.param
    get_settings.cache_clear()


@pytest.fixture
def public(monkeypatch):
    monkeypatch.setenv("CONTACT_EMAIL", "")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


class Server:
    """Records when each request started and how many were open at once."""

    def __init__(self, clock, answer=lambda r, n: httpx.Response(200, json={})):
        self.clock, self.answer = clock, answer
        self.starts, self.open, self.peak = [], 0, 0

    async def __call__(self, request):
        self.starts.append(self.clock.now)
        self.open += 1
        self.peak = max(self.peak, self.open)
        for _ in range(20):
            await _yield(0)
        self.open -= 1
        return self.answer(request, len(self.starts))


def client_for(server):
    return httpx.AsyncClient(transport=httpx.MockTransport(server))


async def test_searches_wait_their_turn(clock, email):
    server = Server(clock)
    client = client_for(server)
    await asyncio.gather(*(get_json(client, LIST, {"query.bibliographic": str(i)}) for i in range(8)))
    per_second, at_once = (3, 3) if email else (1, 1)
    assert len(server.starts) == 8 and server.peak <= at_once
    gaps = [b - a for a, b in zip(server.starts, server.starts[1:])]
    assert min(gaps) >= 1 / per_second - 1e-9


async def test_single_record_lookups_do_not_queue_behind_searches(clock, public):
    server = Server(clock)
    client = client_for(server)
    await asyncio.gather(get_json(client, LIST, {"query": "a"}), get_json(client, ONE))
    assert server.starts[0] == server.starts[1] and server.peak == 2


async def test_other_hosts_are_not_paced(clock, public):
    server = Server(clock)
    client = client_for(server)
    await asyncio.gather(*(get_json(client, "https://api.openalex.org/works", {"q": str(i)}) for i in range(8)))
    assert server.peak == 8 and set(server.starts) == {100.0}


async def test_crossref_429_gets_more_than_one_retry(clock, public):
    server = Server(clock, lambda r, n: httpx.Response(429) if n < 4 else httpx.Response(200, json={"ok": 1}))
    assert await get_json(client_for(server), LIST) == {"ok": 1}
    gaps = [b - a for a, b in zip(server.starts, server.starts[1:])]
    assert gaps == pytest.approx([1.0, 2.0, 4.0])


async def test_crossref_429_still_gives_up(clock, public):
    server = Server(clock, lambda r, n: httpx.Response(429))
    with pytest.raises(UpstreamError, match="429"):
        await get_json(client_for(server), LIST)
    assert len(server.starts) == 4


async def test_crossref_server_error_still_one_retry(clock, public):
    server = Server(clock, lambda r, n: httpx.Response(503))
    with pytest.raises(UpstreamError):
        await get_json(client_for(server), LIST)
    assert len(server.starts) == 2


async def test_cancelled_waiter_does_not_block_the_queue(clock, public):
    server = Server(clock)
    client = client_for(server)
    first = asyncio.create_task(get_json(client, LIST))
    second = asyncio.create_task(get_json(client, LIST))
    await _yield(0)
    second.cancel()
    first.cancel()
    await asyncio.gather(first, second, return_exceptions=True)
    assert await asyncio.wait_for(get_json(client, LIST), 2) == {}
