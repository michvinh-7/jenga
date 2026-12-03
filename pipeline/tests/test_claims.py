"""Topple Live: POST /claims/check, claim extraction validation and the evidence search."""

from __future__ import annotations

import json
import re

import httpx
import pytest

from topple_pipeline import api as api_mod
from topple_pipeline import http
from topple_pipeline.api import create_app
from topple_pipeline.claims import MAX_CLAIMS, MAX_INPUT_CHARS, validate
from topple_pipeline.config import Settings
from topple_pipeline.store import Store

from fakes import World, abstract_for, invert

TEXT = (
    "AI tutoring improves exam scores in adults (Smith 2020, doi:10.1000/a). "
    "Studies show that the treatment clearly improved outcomes in adults. "
    "I think this is exciting."
)
NAMED = "AI tutoring improves exam scores in adults (Smith 2020, doi:10.1000/a)."
UNCITED = "Studies show that the treatment clearly improved outcomes in adults."


def claims_answer() -> dict:
    return {"claims": [
        {"text": NAMED, "sources": [{"raw": "Smith 2020, doi:10.1000/a", "doi": "10.1000/a", "year": 2020}]},
        {"text": UNCITED, "query": "treatment outcomes adults", "sources": []},
    ]}


class LiveWorld(World):
    """World plus the record_claims tool, OpenAlex keyword search and per-source verdicts."""

    def __init__(self, answer: dict | None = None):
        super().__init__(None)
        self.claims_answer = answer if answer is not None else claims_answer()
        self.search_hits = ["10.5000/found1", "10.5000/found2"]
        self.verdicts: dict[str, str] = {}  # doi -> verdict (default supported)
        self.searches: list[str] = []
        self.extra_abstract = ""  # appended to every search hit's abstract

    async def handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.openalex.org" and "search" in request.url.params:
            self.calls.append("search")
            self.searches.append(request.url.params["search"])
            works = [{
                "id": f"https://openalex.org/W{i}", "doi": f"https://doi.org/{d}", "title": f"Title of {d}",
                "publication_year": 2021, "is_retracted": False,
                "authorships": [{"author": {"display_name": "Bo Lee"}}],
                "abstract_inverted_index": invert(abstract_for(d) + self.extra_abstract),
            } for i, d in enumerate(self.search_hits)]
            return httpx.Response(200, json={"results": works})
        if request.url.host == "api.anthropic.com":
            body = json.loads(request.content)
            name = body["tools"][0]["name"]
            if name == "record_claims":
                self.calls.append("claims")
                return _tool(name, self.claims_answer)
            if name == "grade_support":
                self.calls.append("grade")
                src = re.search(r"<source>\n(.*)\n</source>", body["messages"][0]["content"], re.S).group(1)
                doi = re.search(r"study of (\S+) found", src).group(1)
                verdict = self.verdicts.get(doi, "supported")
                quote = "" if verdict == "cant_verify" else src
                return _tool(name, {"verdict": verdict, "quote": quote, "reason": "Because."})
        return await super().handle(request)


def _tool(name: str, answer: dict) -> httpx.Response:
    return httpx.Response(200, json={
        "stop_reason": "tool_use", "content": [{"type": "tool_use", "id": "t", "name": name, "input": answer}],
        "usage": {"input_tokens": 10, "output_tokens": 5},
    })


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(http, "RETRY_DELAY", 0)


def make_app(tmp_path, world: LiveWorld, api_key: str | None = "sk-test"):
    settings = Settings(database_url="sqlite:///:memory:", anthropic_api_key=api_key,
                        upload_dir=str(tmp_path / "up"), allowed_origins=["http://localhost:3000"],
                        daily_spend_cap_usd=10.0)
    app = create_app(settings, Store(settings.database_url), world.client(), pdf_client=world.client())
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


async def post(c: httpx.AsyncClient, text: str, **kw) -> httpx.Response:
    return await c.post("/claims/check", json={"text": text}, **kw)


# ---- end to end -------------------------------------------------------------

async def test_named_and_uncited_claims_each_get_a_mini_tower(tmp_path):
    world = LiveWorld()
    async with make_app(tmp_path, world) as c:
        r = await post(c, TEXT)
    assert r.status_code == 200, r.text
    named, uncited = r.json()["claims"]

    assert named["verdict"] == "supported" and named["state"] == "stable"
    assert named["span"] == [0, len(NAMED)] and TEXT[slice(*named["span"])] == NAMED
    assert named["origins"] == {"c1n1": "named"}
    edges = named["graph"]["edges"]
    assert [(e["from"], e["to"], e["role"], e["verdict"]) for e in edges] == [("c1n1", "c1", "central", "supported")]
    assert edges[0]["evidence"]["quote"] == abstract_for("10.1000/a")

    assert uncited["origins"] == {"c2f1": "found", "c2f2": "found"}
    assert {e["role"] for e in uncited["graph"]["edges"]} == {"context"}
    assert uncited["verdict"] == "supported"
    assert world.calls.count("search") == 1  # only the claim that named no source is searched


async def test_retracted_named_source_sinks_the_claim(tmp_path):
    world = LiveWorld()
    world.retracted.add("10.1000/a")
    async with make_app(tmp_path, world) as c:
        named = (await post(c, TEXT)).json()["claims"][0]
    cit = next(n for n in named["graph"]["nodes"] if n["id"] == "c1n1")
    assert cit["status"] == "retracted"
    assert named["verdict"] == "unsupported" and named["state"] == "fallen"


async def test_mixed_found_evidence_wobbles_instead_of_falling(tmp_path):
    world = LiveWorld()
    world.verdicts["10.5000/found2"] = "contradicted"
    async with make_app(tmp_path, world) as c:
        uncited = (await post(c, TEXT)).json()["claims"][1]
    assert uncited["verdict"] == "shaky" and uncited["score"] == pytest.approx(0.5)


async def test_unrelated_search_hits_leave_the_claim_unverified(tmp_path):
    world = LiveWorld()
    world.verdicts.update({"10.5000/found1": "cant_verify", "10.5000/found2": "cant_verify"})
    async with make_app(tmp_path, world) as c:
        uncited = (await post(c, TEXT)).json()["claims"][1]
    assert uncited["verdict"] == "unverified" and uncited["score"] is None


async def test_no_search_hits_leave_the_claim_floating(tmp_path):
    world = LiveWorld()
    world.search_hits = []
    async with make_app(tmp_path, world) as c:
        uncited = (await post(c, TEXT)).json()["claims"][1]
    assert uncited["state"] == "floating" and uncited["verdict"] == "unverified"
    assert uncited["graph"]["edges"] == []


async def test_repeat_check_uses_the_caches(tmp_path):
    world = LiveWorld()
    async with make_app(tmp_path, world) as c:
        first = (await post(c, TEXT)).json()
        n_search, n_grade = world.calls.count("search"), world.calls.count("grade")
        second = (await post(c, TEXT)).json()
    assert world.calls.count("search") == n_search and world.calls.count("grade") == n_grade
    assert first["claims"] == second["claims"]


async def test_text_with_no_claims_returns_an_empty_list(tmp_path):
    async with make_app(tmp_path, LiveWorld({"claims": []})) as c:
        r = await post(c, "What a lovely day.")
    assert r.status_code == 200 and r.json()["claims"] == []


async def test_unusable_extraction_is_502(tmp_path):
    async with make_app(tmp_path, LiveWorld({"nope": 1})) as c:
        r = await post(c, TEXT)
    assert r.status_code == 502 and r.json()["detail"] == "Couldn't pick out the claims in this text"


# ---- request checks -----------------------------------------------------------

async def test_rejects_bad_requests(tmp_path):
    async with make_app(tmp_path, LiveWorld()) as c:
        assert (await post(c, "   ")).status_code == 400
        assert (await c.post("/claims/check", json={"txt": "x"})).status_code == 400
        assert (await c.post("/claims/check", content=b"{", headers={"content-type": "application/json"})).status_code == 400
        assert (await c.post("/claims/check", data={"text": "x"})).status_code == 415
        assert (await post(c, "x" * (MAX_INPUT_CHARS + 1))).status_code == 413


async def test_without_a_key_is_503(tmp_path):
    async with make_app(tmp_path, LiveWorld(), api_key=None) as c:
        assert (await post(c, TEXT)).status_code == 503


async def test_rate_limit_per_ip(tmp_path, monkeypatch):
    monkeypatch.setattr(api_mod, "CLAIMS_RATE_LIMIT", 2)
    async with make_app(tmp_path, LiveWorld()) as c:
        assert (await post(c, TEXT)).status_code == 200
        assert (await post(c, TEXT)).status_code == 200
        r = await post(c, TEXT)
    assert r.status_code == 429


async def test_paper_routes_are_untouched_by_claim_checks(tmp_path, monkeypatch):
    """Claim checks have their own limit: they never use up the 3 papers per hour."""
    monkeypatch.setattr(api_mod, "CLAIMS_RATE_LIMIT", 100)
    async with make_app(tmp_path, LiveWorld()) as c:
        for _ in range(5):
            assert (await post(c, TEXT)).status_code == 200
        r = await c.post("/papers", json={"text": "A paper\n\nbody"})
    assert r.status_code == 200


# ---- extraction validation ----------------------------------------------------

def test_validate_drops_bad_items_dedupes_and_caps():
    raw = {"claims": [
        {"text": "  A   claim. ", "sources": [{"raw": "X 2020", "year": True}, {"nope": 1}]},
        {"text": "A claim.", "sources": []},
        {"text": 5, "sources": []},
        "junk",
        *({"text": f"Claim {i}.", "sources": []} for i in range(10)),
    ]}
    drafts = validate(raw)
    assert drafts is not None and len(drafts) == MAX_CLAIMS
    assert drafts[0].text == "A claim." and drafts[0].id == "c1"
    assert [r.raw for r in drafts[0].named] == ["X 2020"] and drafts[0].named[0].year is None
    assert validate({"claims": "x"}) is None and validate([]) is None


# ---- search queries and usage ---------------------------------------------------

async def test_evidence_search_uses_the_keyword_query(tmp_path):
    world = LiveWorld()
    async with make_app(tmp_path, world) as c:
        uncited = (await post(c, TEXT)).json()["claims"][1]
    assert world.searches == ["treatment outcomes adults"]
    assert uncited["query"] == "treatment outcomes adults"


async def test_search_falls_back_to_the_claim_without_a_usable_query(tmp_path):
    answer = claims_answer()
    answer["claims"][1]["query"] = "outcomes"  # one word: too vague to search on
    world = LiveWorld(answer)
    async with make_app(tmp_path, world) as c:
        uncited = (await post(c, TEXT)).json()["claims"][1]
    assert world.searches == [UNCITED]
    assert uncited["query"] is None


async def test_named_claims_report_no_query(tmp_path):
    async with make_app(tmp_path, LiveWorld()) as c:
        named = (await post(c, TEXT)).json()["claims"][0]
    assert named["query"] is None


async def test_response_reports_time_and_cost(tmp_path):
    async with make_app(tmp_path, LiveWorld()) as c:
        usage = (await post(c, TEXT)).json()["usage"]
    assert set(usage) == {"seconds", "cost_usd"}
    assert usage["seconds"] >= 0 and usage["cost_usd"] >= 0


async def test_author_year_citation_that_cannot_be_looked_up_gets_the_search(tmp_path):
    answer = {"claims": [{"text": NAMED, "query": "AI tutoring exam scores adults",
                          "sources": [{"raw": "Smith 2020", "year": 2020}]}]}
    world = LiveWorld(answer)
    async with make_app(tmp_path, world) as c:
        claim = (await post(c, TEXT)).json()["claims"][0]
    roles = {e["from"]: e["role"] for e in claim["graph"]["edges"]}
    assert roles == {"c1n1": "context", "c1f1": "context", "c1f2": "context"}
    assert claim["origins"]["c1n1"] == "named" and claim["origins"]["c1f1"] == "found"
    assert world.searches == ["AI tutoring exam scores adults"]
    assert claim["verdict"] == "supported"  # from the found papers; the unresolvable citation can't count
    assert claim["query"] == "AI tutoring exam scores adults"


async def test_fabricated_doi_sinks_the_claim_without_searching(tmp_path):
    world = LiveWorld()
    world.unknown.add("10.1000/a")  # no registry knows it: positive evidence it doesn't exist
    async with make_app(tmp_path, world) as c:
        named = (await post(c, TEXT)).json()["claims"][0]
    cit = next(n for n in named["graph"]["nodes"] if n["id"] == "c1n1")
    assert cit["status"] == "not_found"
    assert named["verdict"] == "unsupported"
    assert world.searches == ["treatment outcomes adults"]  # only the uncited claim searched


# ---- number check ------------------------------------------------------------------

STAT = "Students using AI tutors improve exam scores by 45% compared with lectures."


def stat_answer() -> dict:
    return {"claims": [{"text": STAT, "query": "AI tutoring exam scores", "sources": []}]}


async def test_a_figure_missing_from_every_backing_abstract_is_flagged(tmp_path):
    async with make_app(tmp_path, LiveWorld(stat_answer())) as c:
        claim = (await post(c, STAT)).json()["claims"][0]
    assert claim["verdict"] == "supported"  # the words are backed...
    assert claim["numbers"] == {"status": "unconfirmed", "figures": [{"text": "45%", "found_in": []}]}  # ...the 45% isn't


async def test_a_figure_in_a_backing_abstract_is_confirmed(tmp_path):
    world = LiveWorld(stat_answer())
    world.extra_abstract = " Exam scores rose by 45 percent."
    async with make_app(tmp_path, world) as c:
        claim = (await post(c, STAT)).json()["claims"][0]
    assert claim["numbers"] == {"status": "confirmed", "figures": [{"text": "45%", "found_in": ["c1f1", "c1f2"]}]}


async def test_only_supporting_sources_count_for_figures(tmp_path):
    world = LiveWorld(stat_answer())
    world.extra_abstract = " Exam scores rose by 45 percent."
    world.verdicts.update({"10.5000/found1": "contradicted", "10.5000/found2": "cant_verify"})
    async with make_app(tmp_path, world) as c:
        claim = (await post(c, STAT)).json()["claims"][0]
    assert claim["numbers"]["status"] == "no_support"


async def test_citation_numbers_are_not_checked(tmp_path):
    async with make_app(tmp_path, LiveWorld()) as c:
        named = (await post(c, TEXT)).json()["claims"][0]
    assert named["numbers"] == {"status": "no_figures", "figures": []}  # "Smith 2020", the DOI


async def test_a_named_source_without_an_abstract_is_graded_against_europe_pmcs(tmp_path):
    world = LiveWorld()
    world.no_abstract.add("10.1000/a")
    world.europepmc["10.1000/a"] = "A study of 10.1000/a found, says Europe PMC, that sleep helps."  # shape this fake grader reads
    async with make_app(tmp_path, world) as c:
        named = (await post(c, TEXT)).json()["claims"][0]
    assert named["graph"]["edges"][0]["evidence"]["quote"] == world.europepmc["10.1000/a"]


async def test_live_does_not_apply_the_towers_percentage_caution(tmp_path, monkeypatch):
    import inspect

    from topple_pipeline import claims as claims_mod

    seen = []
    real = claims_mod.grade_edge

    async def spy(*args, **kwargs):
        seen.append(kwargs.get("cautious", inspect.signature(real).parameters["cautious"].default))
        return await real(*args, **kwargs)

    monkeypatch.setattr(claims_mod, "grade_edge", spy)
    async with make_app(tmp_path, LiveWorld()) as c:
        assert (await post(c, TEXT)).status_code == 200
    assert seen and not any(seen)


# ---- retracted papers that only the search surfaced --------------------------

async def uncited_claim(tmp_path, world):
    async with make_app(tmp_path, world) as c:
        return (await post(c, TEXT)).json()["claims"][1]


async def test_a_retracted_search_hit_cannot_sink_an_uncited_claim(tmp_path):
    world = LiveWorld()
    world.retracted.add("10.5000/found1")
    world.verdicts.update({"10.5000/found1": "cant_verify", "10.5000/found2": "cant_verify"})
    claim = await uncited_claim(tmp_path, world)
    assert claim["verdict"] == "unverified" and claim["score"] is None
    assert claim["origins"] == {"c2f2": "found"}
    assert [e["from"] for e in claim["graph"]["edges"]] == ["c2f2"]
    assert not any(n["id"] == "c2f1" for n in claim["graph"]["nodes"])


async def test_a_retracted_search_hit_counts_for_nothing_even_when_it_agrees(tmp_path):
    world = LiveWorld()
    world.retracted.add("10.5000/found1")
    claim = await uncited_claim(tmp_path, world)
    assert claim["verdict"] == "supported"
    assert list(claim["origins"]) == ["c2f2"]


async def test_a_retracted_search_hit_is_never_sent_for_grading(tmp_path):
    clean, dirty = LiveWorld(), LiveWorld()
    dirty.retracted.add("10.5000/found1")
    await uncited_claim(tmp_path, clean)
    await uncited_claim(tmp_path, dirty)
    assert dirty.calls.count("grade") == clean.calls.count("grade") - 1


async def test_the_search_asks_openalex_to_leave_retracted_works_out(tmp_path):
    world = LiveWorld()
    filters = []
    real = world.handle

    async def spy(request):
        if request.url.host == "api.openalex.org" and "search" in request.url.params:
            filters.append(request.url.params.get("filter"))
        return await real(request)

    world.handle = spy
    await uncited_claim(tmp_path, world)
    assert filters == ["has_abstract:true,is_retracted:false"]
