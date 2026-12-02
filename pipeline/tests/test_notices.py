import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from topple_pipeline import http, resolve
from topple_pipeline.config import get_settings
from topple_pipeline.extract import RefInput
from topple_pipeline.http import make_client
from topple_pipeline.notices import NoticeResult, check_notices, citation_node
from topple_pipeline.resolve import Resolved, resolve_reference
from topple_pipeline.store import Store

DATA = Path(__file__).parent / "http"
DOI = "10.1234/abc.2020.1"
T0 = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)


def load(name):
    return json.loads((DATA / f"{name}.json").read_text())


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(http, "RETRY_DELAY", 0)
    monkeypatch.delenv("CONTACT_EMAIL", raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


class Net:
    def __init__(self, resp):
        self.resp = resp
        self.requests = []
        self.client = make_client(httpx.MockTransport(self.handle))

    def handle(self, request):
        self.requests.append(request)
        return self.resp


def store():
    return Store("sqlite:///:memory:")


def body(items, total=None):
    total = len(items) if total is None else total
    return httpx.Response(200, json={"status": "ok", "message": {"total-results": total, "items": items}})


def notice(ndoi, typ, target=DOI):
    return {"DOI": ndoi, "update-to": [{"DOI": target, "type": typ, "label": typ}]}


async def run(resp, doi=DOI, oa=None, st=None):
    net = Net(resp)
    res = await check_notices(net.client, st or store(), doi, oa)
    return res, net


# ---- check_notices -------------------------------------------------------

async def test_retraction():
    res, _ = await run(httpx.Response(200, json=load("crossref_updates_retraction")))
    assert res == NoticeResult("retracted", "https://doi.org/10.1234/notice.ret.1", True)


async def test_correction_only():
    res, _ = await run(httpx.Response(200, json=load("crossref_updates_correction")))
    assert res == NoticeResult("corrected", "https://doi.org/10.1234/notice.corr.1", True)


async def test_none():
    res, _ = await run(httpx.Response(200, json=load("crossref_updates_none")))
    assert res == NoticeResult("ok", None, True)


async def test_correction_and_retraction_retracted_wins():
    items = [notice("10.1/C", "correction"), notice("10.1/R", "retraction")]
    res, _ = await run(body(items))
    assert res == NoticeResult("retracted", "https://doi.org/10.1/r", True)


async def test_withdrawal_is_retracted():
    res, _ = await run(body([notice("10.1/w", "withdrawal")]))
    assert res.status == "retracted"


@pytest.mark.parametrize("typ", ["expression_of_concern", "expression-of-concern"])
async def test_concern_spellings(typ):
    res, _ = await run(body([notice("10.1/e", typ)]))
    assert res == NoticeResult("concern", "https://doi.org/10.1/e", True)


@pytest.mark.parametrize("typ", ["erratum", "corrigendum"])
async def test_corrected_spellings(typ):
    res, _ = await run(body([notice("10.1/e", typ)]))
    assert res.status == "corrected"


async def test_concern_beats_correction():
    res, _ = await run(body([notice("10.1/c", "correction"), notice("10.1/e", "expression_of_concern")]))
    assert res == NoticeResult("concern", "https://doi.org/10.1/e", True)


async def test_first_wins_when_tied():
    res, _ = await run(body([notice("10.1/A", "retraction"), notice("10.1/B", "withdrawal")]))
    assert res.notice_url == "https://doi.org/10.1/a"


async def test_unknown_type_ignored():
    res, _ = await run(body([notice("10.1/x", "new_edition"), notice("10.1/y", "addendum")]))
    assert res == NoticeResult("ok", None, True)


async def test_notice_for_other_doi_ignored():
    res, _ = await run(body([notice("10.1/r", "retraction", target="10.9999/other")]))
    assert res == NoticeResult("ok", None, True)


async def test_doi_match_case_insensitive_and_prefixed():
    items = [notice("10.1/r", "retraction", target="https://doi.org/10.1234/ABC.2020.1")]
    res, _ = await run(body(items), doi="10.1234/ABC.2020.1")
    assert res.status == "retracted"


async def test_multi_update_entries_only_ours_counts():
    item = {"DOI": "10.1/n", "update-to": [
        {"DOI": "10.9/other", "type": "retraction"}, {"DOI": DOI, "type": "correction"}]}
    res, _ = await run(body([item]))
    assert res.status == "corrected"


async def test_malformed_items_skipped():
    items = ["junk", None, {"DOI": "10.1/a"}, {"DOI": "10.1/b", "update-to": "x"},
             {"DOI": "10.1/c", "update-to": [None, "s", {"DOI": DOI}, {"type": "retraction"}]},
             {"update-to": [{"DOI": DOI, "type": "retraction"}]},
             notice("10.1/ok", "correction")]
    res, _ = await run(body(items))
    assert res == NoticeResult("corrected", "https://doi.org/10.1/ok", True)


async def test_request_url_and_params(monkeypatch):
    monkeypatch.setenv("CONTACT_EMAIL", "me@example.org")
    get_settings.cache_clear()
    _, net = await run(body([]), doi="10.1234/ABC.2020.1")
    assert len(net.requests) == 1
    u = net.requests[0].url
    assert f"{u.scheme}://{u.host}{u.path}" == "https://api.crossref.org/works"
    q = parse_qs(urlparse(str(u)).query)
    assert q == {"filter": ["updates:10.1234/abc.2020.1"], "rows": ["100"], "mailto": ["me@example.org"]}


@pytest.mark.parametrize("resp", [
    httpx.Response(200, json={"status": "ok"}),
    httpx.Response(200, json={"message": {"items": "x"}}),
    httpx.Response(200, json={"message": []}),
    httpx.Response(200, json=[1]),
    httpx.Response(404, json={"error": "nope"}),
    httpx.Response(503),
])
async def test_bad_response_is_ok_unchecked(resp):
    st = store()
    res, _ = await run(resp, st=st)
    assert res == NoticeResult("ok", None, False)
    assert st.cache_get("notices", DOI) is None


async def test_upstream_503_throughout_gives_up_after_two_rounds():
    net = Net(httpx.Response(503))
    res = await check_notices(net.client, store(), DOI)
    assert res == NoticeResult("ok", None, False)
    assert len(net.requests) == 4


async def test_a_second_round_rescues_a_rate_limited_lookup():
    answers = iter([httpx.Response(429), httpx.Response(429),
                    httpx.Response(200, json=load("crossref_updates_retraction"))])
    net = Net(None)
    net.handle = lambda request: (net.requests.append(request), next(answers))[1]
    net.client = make_client(httpx.MockTransport(net.handle))
    res = await check_notices(net.client, store(), DOI)
    assert res == NoticeResult("retracted", "https://doi.org/10.1234/notice.ret.1", True)


async def test_openalex_retracted_crossref_none():
    res, _ = await run(body([]), oa=True)
    assert res == NoticeResult("retracted", None, True)


async def test_openalex_retracted_plus_crossref_notice_keeps_url():
    res, _ = await run(body([notice("10.1/r", "retraction")]), oa=True)
    assert res == NoticeResult("retracted", "https://doi.org/10.1/r", True)


async def test_openalex_retracted_beats_crossref_correction():
    res, _ = await run(body([notice("10.1/c", "correction")]), oa=True)
    assert res.status == "retracted"


@pytest.mark.parametrize("oa", [False, None])
async def test_openalex_not_retracted_adds_nothing(oa):
    res, _ = await run(body([]), oa=oa)
    assert res == NoticeResult("ok", None, True)


@pytest.mark.parametrize("resp", [httpx.Response(503), httpx.Response(404), httpx.Response(200, json={})])
async def test_openalex_retracted_survives_crossref_failure(resp):
    res, _ = await run(resp, oa=True)
    assert res == NoticeResult("retracted", None, False)


async def test_comma_doi_no_request():
    net = Net(body([]))
    res = await check_notices(net.client, store(), "10.1234/a,b")
    assert res == NoticeResult("ok", None, False)
    assert net.requests == []
    res = await check_notices(net.client, store(), "10.1234/a,b", True)
    assert res == NoticeResult("retracted", None, False)
    assert net.requests == []


async def test_unusable_doi_no_request():
    net = Net(body([]))
    res = await check_notices(net.client, store(), "not a doi")
    assert res == NoticeResult("ok", None, False)
    assert net.requests == []


@pytest.mark.parametrize("typ,expected", [
    ("removal", "retracted"), ("partial_retraction", "concern"),
    ("retraction", "retracted"), ("withdrawal", "retracted"),
    ("expression_of_concern", "concern"), ("correction", "corrected"),
])
async def test_type_mapping(typ, expected):
    res, _ = await run(body([notice("10.1/n", typ)]))
    assert res == NoticeResult(expected, "https://doi.org/10.1/n", True)


async def test_self_updating_removal():
    res, _ = await run(body([notice(DOI, "removal")]))
    assert res == NoticeResult("retracted", f"https://doi.org/{DOI}", True)


async def test_top_level_type_ignored():
    item = {"DOI": "10.1/n", "type": "retraction", "update-to": [{"DOI": DOI, "type": "correction"}]}
    res, _ = await run(body([item]))
    assert res.status == "corrected"
    item = {"DOI": "10.1/n", "type": "journal-article", "update-to": [{"DOI": DOI, "type": "retraction"}]}
    res, _ = await run(body([item]))
    assert res.status == "retracted"


def filler(n):
    return [notice(f"10.1/f{i}", "correction", target=f"10.9/o{i}") for i in range(n)]


async def test_truncated_page_without_retraction_is_unchecked():
    st = store()
    res, net = await run(body(filler(99) + [notice("10.1/c", "correction")], total=150), st=st)
    assert res == NoticeResult("corrected", "https://doi.org/10.1/c", False)
    assert st.cache_get("notices", DOI) is None


async def test_truncated_page_with_retraction_is_decisive():
    res, _ = await run(body(filler(99) + [notice("10.1/r", "removal")], total=150))
    assert res == NoticeResult("retracted", "https://doi.org/10.1/r", True)


async def test_complete_page_is_checked():
    res, _ = await run(body(filler(100), total=100))
    assert res == NoticeResult("ok", None, True)


async def test_missing_total_checked_only_when_page_not_full():
    full = httpx.Response(200, json={"message": {"items": filler(100)}})
    res, _ = await run(full)
    assert res.checked is False
    short = httpx.Response(200, json={"message": {"items": filler(3)}})
    res, _ = await run(short)
    assert res.checked is True
    odd = httpx.Response(200, json={"message": {"total-results": "9", "items": filler(100)}})
    res, _ = await run(odd)
    assert res.checked is False


async def test_catch_all_degrades(monkeypatch):
    class Boom:
        def cache_get(self, *a):
            raise RuntimeError("db down")
    net = Net(body([]))
    assert await check_notices(net.client, Boom(), DOI) == NoticeResult("ok", None, False)
    assert await check_notices(net.client, Boom(), DOI, True) == NoticeResult("retracted", None, False)


@pytest.mark.parametrize("cached_at", [
    "2026-11-28T11:00:00", "garbage", None, 5,
    "2026-11-28T13:00:00+00:00",  # future
    "2026-11-27T12:00:00+00:00",  # exactly 24 h
])
async def test_notices_cache_bad_cached_at_is_miss(monkeypatch, cached_at):
    monkeypatch.setattr(resolve, "utcnow", lambda: T0)
    st = store()
    st.cache_put("notices", DOI, {"status": "ok", "notice_url": None, "checked": True, "cached_at": cached_at})
    res, net = await run(body([notice("10.1/r", "retraction")]), st=st)
    assert res.status == "retracted" and len(net.requests) == 1


# ---- cache ---------------------------------------------------------------

async def test_cache_hit_zero_calls(monkeypatch):
    monkeypatch.setattr(resolve, "utcnow", lambda: T0)
    st = store()
    net = Net(httpx.Response(200, json=load("crossref_updates_retraction")))
    first = await check_notices(net.client, st, DOI)
    again = await check_notices(net.client, st, "https://doi.org/10.1234/ABC.2020.1")
    assert again == first
    assert len(net.requests) == 1
    assert st.cache_get("notices", DOI)["cached_at"] == T0.isoformat()


async def test_cache_hit_still_applies_openalex(monkeypatch):
    monkeypatch.setattr(resolve, "utcnow", lambda: T0)
    st = store()
    net = Net(body([]))
    await check_notices(net.client, st, DOI)
    res = await check_notices(net.client, st, DOI, True)
    assert res == NoticeResult("retracted", None, True)
    assert len(net.requests) == 1


async def test_unchecked_not_cached():
    st = store()
    await run(httpx.Response(503), st=st)
    assert st.cache_get("notices", DOI) is None


async def test_notices_cache_expires_after_24h(monkeypatch):
    clock = {"t": T0}
    monkeypatch.setattr(resolve, "utcnow", lambda: clock["t"])
    st = store()
    net = Net(body([]))
    await check_notices(net.client, st, DOI)
    clock["t"] = T0 + timedelta(hours=23, minutes=59)
    await check_notices(net.client, st, DOI)
    assert len(net.requests) == 1
    clock["t"] = T0 + timedelta(hours=24, minutes=1)
    await check_notices(net.client, st, DOI)
    assert len(net.requests) == 2


async def test_notices_cache_without_cached_at_is_miss():
    st = store()
    st.cache_put("notices", DOI, {"status": "ok", "notice_url": None, "checked": True})
    res, net = await run(body([notice("10.1/r", "retraction")]), st=st)
    assert res.status == "retracted"
    assert len(net.requests) == 1


async def test_malformed_notices_cache_is_miss(monkeypatch):
    monkeypatch.setattr(resolve, "utcnow", lambda: T0)
    st = store()
    st.cache_put("notices", DOI, {"status": "bogus", "notice_url": None, "checked": True,
                                  "cached_at": T0.isoformat()})
    res, net = await run(body([]), st=st)
    assert res == NoticeResult("ok", None, True)
    assert len(net.requests) == 1


async def test_resolve_cache_expires_after_24h(monkeypatch):
    clock = {"t": T0}
    monkeypatch.setattr(resolve, "utcnow", lambda: clock["t"])
    st = store()
    work = {"id": "https://openalex.org/W1", "title": "T", "publication_year": 2020,
            "doi": f"https://doi.org/{DOI}", "is_retracted": False,
            "authorships": [{"author": {"display_name": "Maria Alvarez"}}]}
    calls = []

    def handle(request):
        calls.append(str(request.url))
        return httpx.Response(200, json=work)

    client = make_client(httpx.MockTransport(handle))
    ref = RefInput(id="cit_1", raw="x", doi=DOI, pmid=None, title=None, year=None,
                   venue=None, kind="journal_article")
    r1 = await resolve_reference(client, st, ref)
    assert r1.found == "found" and r1.openalex_is_retracted is False
    assert "cached_at" in st.cache_get("resolve", DOI)
    clock["t"] = T0 + timedelta(hours=1)
    r2 = await resolve_reference(client, st, ref)
    assert r2 == r1 and len(calls) == 1
    work["is_retracted"] = True
    clock["t"] = T0 + timedelta(hours=25)
    r3 = await resolve_reference(client, st, ref)
    assert len(calls) == 2 and r3.openalex_is_retracted is True


# ---- citation_node -------------------------------------------------------

def resolved(found="found", doi=DOI):
    return Resolved(ref_id="cit_1", found=found, doi=doi, title="T", year=2020,
                    abstract=None, label="Alvarez 2020")


@pytest.mark.parametrize("status", ["ok", "corrected", "concern", "retracted"])
def test_node_status_from_notice(status):
    url = None if status == "ok" else "https://doi.org/10.1/n"
    n = citation_node(resolved(), NoticeResult(status, url, True))
    assert (n.id, n.layer, n.label, n.doi, n.status) == ("cit_1", "citation", "Alvarez 2020", DOI, status)
    assert n.evidence == (None if url is None else {"notice_url": url})
    assert n.health is None


def test_node_no_notice_is_ok():
    n = citation_node(resolved(), None)
    assert n.status == "ok" and n.evidence is None


@pytest.mark.parametrize("found", ["not_found", "unresolved"])
def test_node_lookup_status_wins_over_notice(found):
    n = citation_node(resolved(found), NoticeResult("retracted", "https://doi.org/10.1/n", True))
    assert n.status == found and n.evidence is None


def test_node_unavailable_evidence():
    n = citation_node(resolved(), NoticeResult("ok", None, False))
    assert n.status == "ok" and n.evidence == {"notice_check": "unavailable"}


def test_node_retracted_unchecked_has_no_unavailable_marker():
    n = citation_node(resolved(), NoticeResult("retracted", None, False))
    assert n.status == "retracted" and n.evidence is None


def test_node_no_doi():
    n = citation_node(resolved(doi=None), None)
    assert n.doi is None
