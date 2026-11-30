import asyncio
import json
from datetime import datetime, timezone

import httpx
import pytest

from topple_pipeline import http
from topple_pipeline.claude import PRICES, ClaudeClient, ClaudeError, SpendMeter
from topple_pipeline.store import Store

KEY = "sk-ant-SECRETKEY"
TOOL = {"name": "emit", "description": "d", "input_schema": {"type": "object"}}


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(http, "RETRY_DELAY", 0)


@pytest.fixture
def store():
    return Store("sqlite:///:memory:")


def today():
    return datetime.now(timezone.utc).date()


def ok(inp=None, usage=(1000, 500), stop="tool_use", name="emit"):
    return httpx.Response(200, json={
        "stop_reason": stop,
        "content": [
            {"type": "text", "text": "hi"},
            {"type": "tool_use", "id": "t", "name": name, "input": inp or {"x": 1}},
        ],
        "usage": {"input_tokens": usage[0], "output_tokens": usage[1]},
    })


def make(store, handler, key=KEY, cap=10.0):
    meter = SpendMeter(store, cap)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), timeout=15.0)
    return ClaudeClient(client, key, meter), meter


async def test_request_shape_and_result(store):
    seen = {}

    def h(r):
        seen["req"] = r
        seen["body"] = json.loads(r.content)
        return ok()

    cc, _ = make(store, h)
    out = await cc.call_tool("claude-sonnet-5-5", "SYS", "USER", TOOL, 500, effort="medium", timeout=240.0)
    assert out == {"x": 1}
    r, b = seen["req"], seen["body"]
    assert str(r.url) == "https://api.anthropic.com/v1/messages"
    assert r.headers["x-api-key"] == KEY
    assert r.headers["anthropic-version"] == "2023-06-01"
    assert r.headers["anthropic-beta"] == "server-side-fallback-2026-07-01"
    assert b["tool_choice"] == {"type": "auto"}
    assert b["fallbacks"] == "default"
    assert b["output_config"] == {"effort": "medium"}
    assert b["tools"] == [TOOL]
    assert b["messages"] == [{"role": "user", "content": "USER"}]  # string content, no prefill
    assert b["max_tokens"] == 500
    assert b["system"].startswith("SYS")
    assert "Respond only by calling the emit tool exactly once." in b["system"]
    for k in ("temperature", "top_p", "top_k", "thinking"):
        assert k not in b
    assert KEY not in r.content.decode()


async def test_default_effort(store):
    seen = {}

    def h(r):
        seen["b"] = json.loads(r.content)
        return ok()

    cc, _ = make(store, h)
    await cc.call_tool("claude-sonnet-5-5", "s", "u", TOOL, 10)
    assert seen["b"]["output_config"] == {"effort": "low"}


async def test_timeout_passed_per_request(store):
    seen = {}

    def h(r):
        seen["t"] = r.extensions["timeout"]
        return ok()

    cc, _ = make(store, h)
    await cc.call_tool("claude-sonnet-5-5", "s", "u", TOOL, 10, timeout=240.0)
    assert seen["t"]["read"] == 240.0


async def test_spend_recorded(store):
    cc, meter = make(store, lambda r: ok(usage=(1_000_000, 500_000)), cap=20.0)
    await cc.call_tool("claude-opus-5-5", "s", "u", TOOL, 10)
    assert store.spend_on(today()) == pytest.approx(4.0 + 10.0)
    assert meter.remaining_today() == pytest.approx(6.0)


def test_meter_math_and_cap(store):
    m = SpendMeter(store, 1.0)
    assert m.record("claude-sonnet-5-5", 100_000, 10_000) == pytest.approx(0.2 + 0.1)
    assert m.remaining_today() == pytest.approx(0.7)
    assert not m.cap_reached()
    m.record("claude-sonnet-5-5", 1_000_000, 0)
    assert m.remaining_today() == 0.0
    assert m.cap_reached()


def test_unknown_model_priced_conservatively(store, caplog):
    m = SpendMeter(store, 100.0)
    with caplog.at_level("WARNING"):
        cost = m.record("claude-mystery", 1_000_000, 1_000_000)
    assert cost == pytest.approx(max(i + o for i, o in PRICES.values()))
    assert "claude-mystery" in caplog.text


async def test_text_only_raises(store):
    cc, _ = make(store, lambda r: httpx.Response(200, json={
        "stop_reason": "end_turn", "content": [{"type": "text", "text": "no"}],
        "usage": {"input_tokens": 1, "output_tokens": 1}}))
    with pytest.raises(ClaudeError):
        await cc.call_tool("claude-sonnet-5-5", "s", "u", TOOL, 10)


async def test_wrong_tool_name_raises(store):
    cc, _ = make(store, lambda r: ok(name="other"))
    with pytest.raises(ClaudeError):
        await cc.call_tool("claude-sonnet-5-5", "s", "u", TOOL, 10)


@pytest.mark.parametrize("stop", ["refusal", "max_tokens"])
async def test_bad_stop_reasons(store, stop):
    cc, _ = make(store, lambda r: ok(stop=stop))
    with pytest.raises(ClaudeError) as e:
        await cc.call_tool("claude-sonnet-5-5", "s", "u", TOOL, 10)
    assert str(e.value)


def _raise(exc):
    def h(r):
        raise exc
    return h


@pytest.mark.parametrize("handler,kind", [
    (_raise(httpx.ReadTimeout("slow")), "timeout"),
    (lambda r: ok(stop="refusal"), "refusal"),
    (lambda r: httpx.Response(429), "http"),
    (lambda r: httpx.Response(400, json={}), "http"),
    (_raise(httpx.ConnectError("down")), "http"),
    (lambda r: httpx.Response(200, content=b"not json"), "invalid"),
    (lambda r: ok(stop="max_tokens"), "invalid"),
    (lambda r: ok(name="other"), "invalid"),
])
async def test_error_kinds(store, handler, kind):
    cc, _ = make(store, handler)
    with pytest.raises(ClaudeError) as e:
        await cc.call_tool("claude-sonnet-5-5", "s", "u", TOOL, 10)
    assert e.value.kind == kind


async def test_missing_key_kind(store):
    cc, _ = make(store, lambda r: ok(), key=None)
    with pytest.raises(ClaudeError) as e:
        await cc.call_tool("claude-sonnet-5-5", "s", "u", TOOL, 10)
    assert e.value.kind == "config"


async def test_timeout_is_not_retried(store):
    calls = []

    def h(r):
        calls.append(1)
        raise httpx.ReadTimeout("slow")

    cc, _ = make(store, h)
    with pytest.raises(ClaudeError, match="Claude timed out"):
        await cc.call_tool("claude-sonnet-5-5", "s", "u", TOOL, 10, timeout=240.0)
    assert len(calls) == 1  # a timed-out call may still be billed and has held a slot long enough


@pytest.mark.parametrize("key", [None, ""])
async def test_no_key_no_request(store, key):
    calls = []

    def h(r):
        calls.append(1)
        return ok()

    cc, _ = make(store, h, key=key)
    with pytest.raises(ClaudeError, match="Claude isn't configured"):
        await cc.call_tool("claude-sonnet-5-5", "s", "u", TOOL, 10)
    assert calls == []


async def test_retry_then_ok(store):
    calls = []

    def h(r):
        calls.append(1)
        return httpx.Response(529) if len(calls) == 1 else ok()

    cc, _ = make(store, h)
    assert await cc.call_tool("claude-sonnet-5-5", "s", "u", TOOL, 10) == {"x": 1}
    assert len(calls) == 2


async def test_429_twice_raises(store):
    calls = []

    def h(r):
        calls.append(1)
        return httpx.Response(429)

    cc, _ = make(store, h)
    with pytest.raises(ClaudeError) as e:
        await cc.call_tool("claude-sonnet-5-5", "s", "u", TOOL, 10)
    assert len(calls) == 2
    assert KEY not in str(e.value)


async def test_timeout_twice_raises(store):
    def h(r):
        raise httpx.ReadTimeout("slow")

    cc, _ = make(store, h)
    with pytest.raises(ClaudeError) as e:
        await cc.call_tool("claude-sonnet-5-5", "s", "u", TOOL, 10)
    assert KEY not in str(e.value)


async def test_400_no_retry(store):
    calls = []

    def h(r):
        calls.append(1)
        return httpx.Response(400, json={"error": "x"})

    cc, _ = make(store, h)
    with pytest.raises(ClaudeError) as e:
        await cc.call_tool("claude-sonnet-5-5", "s", "u", TOOL, 10)
    assert len(calls) == 1
    assert KEY not in str(e.value)


def test_repr_hides_key(store):
    cc, _ = make(store, lambda r: ok())
    assert KEY not in repr(cc)


def fb_response(iterations, top=(412, 264), stop="tool_use"):
    usage = {"input_tokens": top[0], "output_tokens": top[1]}
    if iterations is not None:
        usage["iterations"] = iterations
    return httpx.Response(200, json={
        "stop_reason": stop,
        "content": [{"type": "tool_use", "id": "t", "name": "emit", "input": {"x": 1}}],
        "usage": usage,
    })


@pytest.mark.parametrize("stop", ["refusal", "max_tokens"])
async def test_spend_recorded_on_bad_stop(store, stop):
    cc, _ = make(store, lambda r: ok(stop=stop, usage=(1_000_000, 0)))
    with pytest.raises(ClaudeError):
        await cc.call_tool("claude-sonnet-5-5", "s", "u", TOOL, 10)
    assert store.spend_on(today()) == pytest.approx(2.0)


async def test_spend_recorded_once_across_retry(store):
    calls = []

    def h(r):
        calls.append(1)
        return httpx.Response(503) if len(calls) == 1 else ok(usage=(1_000_000, 0))

    cc, _ = make(store, h)
    await cc.call_tool("claude-sonnet-5-5", "s", "u", TOOL, 10)
    assert store.spend_on(today()) == pytest.approx(2.0)


async def test_fallback_iterations_metered_per_model(store):
    iters = [
        {"type": "message", "model": "claude-sonnet-5-5", "input_tokens": 1_000_000, "output_tokens": 0},
        {"type": "fallback_message", "model": "claude-opus-4-8", "input_tokens": 1_000_000, "output_tokens": 1_000_000},
    ]
    cc, _ = make(store, lambda r: fb_response(iters, top=(1_000_000, 1_000_000)))
    await cc.call_tool("claude-sonnet-5-5", "s", "u", TOOL, 10)
    assert store.spend_on(today()) == pytest.approx(2.0 + 5.0 + 25.0)


@pytest.mark.parametrize("iters", [None, []])
async def test_no_iterations_uses_top_level(store, iters):
    cc, _ = make(store, lambda r: fb_response(iters, top=(1_000_000, 0)))
    await cc.call_tool("claude-sonnet-5-5", "s", "u", TOOL, 10)
    assert store.spend_on(today()) == pytest.approx(2.0)


async def test_malformed_iterations_do_not_raise(store):
    iters = [
        "junk",
        {"model": "claude-sonnet-5-5", "input_tokens": "many", "output_tokens": 0},
        {"model": "claude-sonnet-5-5", "input_tokens": 1_000_000, "output_tokens": 0},
    ]
    cc, _ = make(store, lambda r: fb_response(iters))
    assert await cc.call_tool("claude-sonnet-5-5", "s", "u", TOOL, 10) == {"x": 1}
    assert store.spend_on(today()) == pytest.approx(2.0)


async def test_non_numeric_top_level_usage_does_not_raise(store):
    cc, _ = make(store, lambda r: ok(usage=("x", None)))
    assert await cc.call_tool("claude-sonnet-5-5", "s", "u", TOOL, 10) == {"x": 1}


@pytest.mark.parametrize("status,header,delay", [(429, "4", 4.0), (503, "90", 30.0), (529, "4", 0.25),
                                                 (429, None, 0.25)])
async def test_retry_after_is_honoured(store, monkeypatch, status, header, delay):
    slept = []

    async def fake_sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(http, "retry_sleep", fake_sleep)
    monkeypatch.setattr(http, "RETRY_DELAY", 0.25)
    calls = []

    def h(r):
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(status, headers={"Retry-After": header} if header else {})
        return ok()

    cc, _ = make(store, h)
    assert await cc.call_tool("claude-sonnet-5-5", "s", "u", TOOL, 10) == {"x": 1}
    assert len(calls) == 2 and slept == [delay]


async def test_all_malformed_iterations_fall_back_to_top_level_usage(store):
    iters = ["junk", {"model": "claude-sonnet-5-5", "input_tokens": "many", "output_tokens": 0}]
    cc, _ = make(store, lambda r: fb_response(iters, top=(1_000_000, 0)))
    assert await cc.call_tool("claude-sonnet-5-5", "s", "u", TOOL, 10) == {"x": 1}
    assert store.spend_on(today()) == pytest.approx(2.0)  # not 0: the call was paid for


# ---- per-run spend (final review C2) ----------------------------------------------------------

def test_run_spent_is_zero_outside_a_run(store):
    m = SpendMeter(store, 100.0)
    m.record("claude-sonnet-5-5", 1_000_000, 0)
    assert m.run_spent() == 0.0
    assert store.spend_on(today()) == pytest.approx(2.0)  # the daily total still counts it


async def test_run_scope_sums_this_runs_calls_including_child_tasks(store):
    from topple_pipeline.claude import run_scope
    m = SpendMeter(store, 100.0)
    with run_scope():
        m.record("claude-sonnet-5-5", 1_000_000, 0)
        async with asyncio.TaskGroup() as tg:  # children inherit the run's scope
            for _ in range(3):
                tg.create_task(asyncio.to_thread(m.record, "claude-sonnet-5-5", 500_000, 0))
        assert m.run_spent() == pytest.approx(2.0 + 3 * 1.0)
    assert m.run_spent() == 0.0


async def test_concurrent_run_scopes_are_separate(store):
    from topple_pipeline.claude import run_scope
    m = SpendMeter(store, 100.0)
    seen = {}

    async def run(name: str, calls: int):
        with run_scope():
            for _ in range(calls):
                m.record("claude-sonnet-5-5", 1_000_000, 0)
                await asyncio.sleep(0)  # interleave with the other run
            seen[name] = m.run_spent()

    await asyncio.gather(run("a", 5), run("b", 1))
    assert seen == {"a": pytest.approx(10.0), "b": pytest.approx(2.0)}
    assert store.spend_on(today()) == pytest.approx(12.0)
