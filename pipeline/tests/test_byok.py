"""A visitor's own key: validated, clamped, never stored, never counted against the public cap."""
import httpx
import pytest

from topple_pipeline import api as api_mod
from topple_pipeline.claude import ClaudeClient
from topple_pipeline.gemini import GeminiClient

from test_api import ORIGIN, Rig, TEXT, wait_for

H = {"X-Topple-Provider": "gemini", "X-Topple-Key": "AIzaSyD-example-key-0123456789"}


class Spy:
    """Replaces Runner; remembers what it was built with."""
    built: list = []
    ran: list = []

    def __init__(self, store, bus, client, llm, settings=None):
        self.store, self.bus, self.llm, self.settings = store, bus, llm, settings
        Spy.built.append(self)

    async def run(self, paper_id, source, kind, grade_model):
        Spy.ran.append((paper_id, grade_model))
        self.store.set_status(paper_id, "done")


@pytest.fixture
async def spy_rig(tmp_path, monkeypatch):
    Spy.built, Spy.ran = [], []
    monkeypatch.setattr(api_mod, "Runner", Spy)
    r = Rig(tmp_path, api_key=None)  # the site has no key of its own
    Spy.built.clear()  # the app builds its default runner at startup
    async with r.app.router.lifespan_context(r.app):
        r.http = r.client()
        yield r
        await r.http.aclose()


def post(rig, headers=None, text=TEXT):
    return rig.http.post("/papers", json={"text": text}, headers=headers or {})


async def test_without_a_key_and_without_a_site_key_checking_is_unavailable(spy_rig):
    r = await post(spy_rig)
    assert r.status_code == 503


async def test_gemini_key_runs_on_gemini_with_the_visitors_settings(spy_rig):
    h = {**H, "X-Topple-Extract-Model": "gemini-3.5-flash", "X-Topple-Grade-Model": "gemini-3.1-pro-preview",
         "X-Topple-Run-Budget": "0.5", "X-Topple-Max-Graded-Links": "9999", "X-Topple-Contact": "me@example.org"}
    r = await post(spy_rig, h)
    assert r.status_code == 200
    await wait_for(lambda: Spy.ran)
    own = Spy.built[-1]
    assert isinstance(own.llm, GeminiClient) and not isinstance(own.llm, ClaudeClient)
    assert own.settings.extract_model == "gemini-3.5-flash"
    assert own.settings.run_budget_usd == 0.5
    assert own.settings.max_graded_links <= spy_rig.settings.max_graded_links  # clamped to the server's limit
    assert Spy.ran[-1][1] == "gemini-3.1-pro-preview"
    assert own.llm.meter.to_store is False
    assert spy_rig.store.get_paper(r.json()["id"]).grade_model == "gemini-3.1-pro-preview"


async def test_anthropic_key_uses_the_claude_client(spy_rig):
    r = await post(spy_rig, {"X-Topple-Provider": "anthropic", "X-Topple-Key": "sk-ant-0123456789abcdef"})
    assert r.status_code == 200
    await wait_for(lambda: Spy.ran)
    assert isinstance(Spy.built[-1].llm, ClaudeClient)


async def test_the_key_is_never_stored_or_echoed(spy_rig):
    r = await post(spy_rig, H)
    pid = r.json()["id"]
    assert H["X-Topple-Key"] not in r.text
    await wait_for(lambda: Spy.ran)
    row = spy_rig.store.get_paper(pid)
    assert H["X-Topple-Key"] not in repr(row)


@pytest.mark.parametrize("headers,msg", [
    ({"X-Topple-Provider": "openai", "X-Topple-Key": "sk-0123456789"}, "Anthropic or Gemini"),
    ({"X-Topple-Provider": "gemini", "X-Topple-Key": "short"}, "API key"),
    ({**H, "X-Topple-Grade-Model": "bad model!"}, "grading model"),
    ({**H, "X-Topple-Run-Budget": "abc"}, "spend limit"),
    ({**H, "X-Topple-Run-Budget": "5000"}, "spend limit"),
    ({**H, "X-Topple-Max-Graded-Links": "0"}, "at least 1"),
    ({**H, "X-Topple-Contact": "not an email"}, "contact email"),
])
async def test_bad_settings_are_400_with_a_plain_message_that_never_repeats_the_key(spy_rig, headers, msg):
    r = await post(spy_rig, headers)
    assert r.status_code == 400
    assert msg in r.json()["detail"]
    assert headers["X-Topple-Key"] not in r.text


async def test_settings_test_endpoint_reports_the_providers_answer(spy_rig, monkeypatch):
    async def fake(self, model, system, user, tool, max_tokens, **kw):
        return {"ok": True}

    monkeypatch.setattr(GeminiClient, "call_tool", fake)
    r = await spy_rig.http.post("/settings/test", headers=H)
    assert r.json() == {"ok": True, "provider": "gemini", "model": spy_rig.settings.grade_model_public}

    from topple_pipeline.claude import ClaudeError

    async def boom(self, *a, **k):
        raise ClaudeError("Gemini answered HTTP 401", "http")

    monkeypatch.setattr(GeminiClient, "call_tool", boom)
    r = await spy_rig.http.post("/settings/test", headers=H)
    assert r.json()["ok"] is False and r.json()["message"] == "Gemini answered HTTP 401"
    assert (await spy_rig.http.post("/settings/test")).status_code == 400  # no key


async def test_cors_allows_the_settings_headers(spy_rig):
    r = await spy_rig.http.options("/papers", headers={
        "Origin": ORIGIN, "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "x-topple-key,x-topple-provider,content-type"})
    assert r.status_code == 200
    allowed = r.headers["access-control-allow-headers"].lower()
    assert "x-topple-key" in allowed and "x-topple-provider" in allowed
