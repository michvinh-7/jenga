import json

import httpx
import pytest

from topple_pipeline import http
from topple_pipeline.claude import ClaudeError, SpendMeter
from topple_pipeline.gemini import GeminiClient, to_gemini_schema
from topple_pipeline.store import Store

KEY = "AIza-SECRETKEY"
TOOL = {"name": "emit", "description": "d", "input_schema": {
    "type": "object", "additionalProperties": False,
    "properties": {"x": {"type": "array", "items": {"type": "object", "additionalProperties": False, "properties": {"y": {"type": "string"}}}}}}}


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(http, "RETRY_DELAY", 0)


@pytest.fixture
def store():
    return Store("sqlite:///:memory:")


def ok(args=None, usage=None, finish="STOP", name="emit"):
    return httpx.Response(200, json={
        "candidates": [{"finishReason": finish, "content": {"parts": [{"functionCall": {"name": name, "args": args or {"x": 1}}}]}}],
        "usageMetadata": usage or {"promptTokenCount": 1000, "candidatesTokenCount": 400, "thoughtsTokenCount": 100},
    })


def make(store, handler, key=KEY, to_store=True):
    meter = SpendMeter(store, 10.0, to_store=to_store)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), timeout=15.0)
    return GeminiClient(client, key, meter), meter


def test_schema_drops_keywords_gemini_rejects():
    out = to_gemini_schema(TOOL["input_schema"])
    assert "additionalProperties" not in json.dumps(out)
    assert out["properties"]["x"]["items"]["properties"]["y"] == {"type": "string"}


async def test_request_shape_key_in_header_and_result(store):
    seen = {}

    def h(r):
        seen["r"], seen["b"] = r, json.loads(r.content)
        return ok()

    gc, _ = make(store, h)
    out = await gc.call_tool("gemini-3.5-flash", "SYS", "USER", TOOL, 500)
    assert out == {"x": 1}
    r, b = seen["r"], seen["b"]
    assert str(r.url) == "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash:generateContent"
    assert r.headers["x-goog-api-key"] == KEY and KEY not in str(r.url)
    assert b["toolConfig"]["functionCallingConfig"] == {"mode": "ANY", "allowedFunctionNames": ["emit"]}
    assert b["contents"][0]["parts"][0]["text"] == "USER"
    assert b["generationConfig"]["maxOutputTokens"] == 500
    assert "additionalProperties" not in json.dumps(b["tools"])


async def test_spend_counts_thinking_tokens_as_output(store):
    gc, meter = make(store, lambda r: ok())
    await gc.call_tool("gemini-3.5-flash", "s", "u", TOOL, 100)
    # 1000 in at 0.75/M + (400 + 100) out at 4.50/M
    assert meter.run_spent() == 0.0  # outside a run scope
    from topple_pipeline.claude import _today
    assert store.spend_on(_today()) == pytest.approx(1000 / 1e6 * 0.75 + 500 / 1e6 * 4.50)


async def test_visitor_key_spend_is_not_written_to_the_public_cap(store):
    from topple_pipeline.claude import _today
    gc, _ = make(store, lambda r: ok(), to_store=False)
    await gc.call_tool("gemini-3.5-flash", "s", "u", TOOL, 100)
    assert store.spend_on(_today()) == 0


async def test_no_key_is_a_config_error(store):
    gc, _ = make(store, lambda r: ok(), key=None)
    with pytest.raises(ClaudeError) as e:
        await gc.call_tool("m", "s", "u", TOOL, 10)
    assert e.value.kind == "config"


@pytest.mark.parametrize("resp,kind", [
    (httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}, "candidates": []}), "refusal"),
    (httpx.Response(200, json={"candidates": [{"finishReason": "SAFETY"}]}), "refusal"),
    (httpx.Response(401, json={"error": "bad key"}), "http"),
    (httpx.Response(200, text="not json"), "invalid"),
])
async def test_failures_have_a_kind_and_never_echo_the_key(store, resp, kind):
    gc, _ = make(store, lambda r: resp)
    with pytest.raises(ClaudeError) as e:
        await gc.call_tool("m", "s", "u", TOOL, 10)
    assert e.value.kind == kind and KEY not in str(e.value)


async def test_cut_off_and_wrong_function_are_errors(store):
    gc, _ = make(store, lambda r: ok(finish="MAX_TOKENS"))
    with pytest.raises(ClaudeError, match="cut off"):
        await gc.call_tool("m", "s", "u", TOOL, 10)
    gc, _ = make(store, lambda r: ok(name="other"))
    with pytest.raises(ClaudeError, match="did not call"):
        await gc.call_tool("m", "s", "u", TOOL, 10)


async def test_one_retry_on_429_then_success(store):
    n = {"c": 0}

    def h(r):
        n["c"] += 1
        return httpx.Response(429) if n["c"] == 1 else ok()

    gc, _ = make(store, h)
    assert await gc.call_tool("m", "s", "u", TOOL, 10) == {"x": 1}
    assert n["c"] == 2
