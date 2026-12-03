import json
from pathlib import Path
from urllib.parse import unquote

import httpx
import pytest

from topple_pipeline import http
from topple_pipeline.config import get_settings
from topple_pipeline.extract import RefInput
from topple_pipeline.http import make_client
from topple_pipeline.resolve import normalise_doi, resolve_reference
from topple_pipeline.store import Store

DATA = Path(__file__).parent / "http"


def load(name):
    return json.loads((DATA / f"{name}.json").read_text())


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(http, "RETRY_DELAY", 0)
    monkeypatch.delenv("CONTACT_EMAIL", raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


class Net:
    """Routes by URL substring (first match wins); unrouted calls fail the test."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []
        self.client = make_client(httpx.MockTransport(self.handle))

    def handle(self, request):
        url = str(request.url)
        self.calls.append(url)
        for sub, resp in self.routes:
            if sub in url:
                return resp
        raise AssertionError(f"unexpected call {url}")


def ref(**kw):
    base = dict(id="cit_1", raw="Alvarez M. Sleep. J Sleep 2020.", doi=None, pmid=None,
                title=None, year=None, venue=None, kind="journal_article")
    base.update(kw)
    return RefInput(**base)


def store():
    return Store("sqlite:///:memory:")


def ok(name):
    return httpx.Response(200, json=load(name))


NF = httpx.Response(404)
NO_PMID = ("works/pmid:", NF)  # OpenAlex has nothing under the PMID
E503 = httpx.Response(503)
EMPTY_CR = httpx.Response(200, json={"message": {"items": []}})


async def test_doi_found_openalex_abstract_rebuilt():
    net = Net([("api.openalex.org/works/doi:10.1234/abc.2020.1", ok("openalex_work"))])
    r = await resolve_reference(net.client, store(), ref(doi="10.1234/abc.2020.1"))
    assert r.found == "found"
    assert r.abstract == "Sleep helps memory and improves memory consolidation."
    assert r.title.startswith("Sleep duration")
    assert r.year == 2020 and r.openalex_is_retracted is False
    assert r.label == "Alvarez 2020" and r.doi == "10.1234/abc.2020.1"


async def test_doi_normalisation_variants():
    for raw in ("https://doi.org/10.1234/ABC.2020.1", "doi:10.1234/abc.2020.1",
                "http://dx.doi.org/10.1234/abc.2020.1.", " 10.1234/abc.2020.1;) "):
        net = Net([("api.openalex.org/works/doi:10.1234/abc.2020.1", ok("openalex_work"))])
        r = await resolve_reference(net.client, store(), ref(doi=raw))
        assert r.found == "found", raw
        assert r.doi == "10.1234/abc.2020.1"


async def test_doi_path_is_quoted():
    net = Net([("api.openalex.org/works/doi:", ok("openalex_work"))])
    await resolve_reference(net.client, store(), ref(doi="10.1002/(sici)1097<x>y"))
    assert "10.1002/(sici)1097%3Cx%3Ey" in net.calls[0]


async def test_crossref_fallback_on_openalex_404():
    net = Net([("api.openalex.org", NF), ("api.crossref.org/works/10.1234", ok("crossref_work"))])
    r = await resolve_reference(net.client, store(), ref(doi="10.1234/abc.2020.1"))
    assert r.found == "found" and r.year == 2020
    assert r.abstract == "Sleep helps memory & learning."
    assert r.openalex_is_retracted is None
    assert r.label == "Alvarez 2020"


async def test_doi_missing_everywhere_handle_404_or_100_is_not_found():
    for handle in (NF, ok("doi_handle_missing")):
        net = Net([("api.openalex.org", NF), ("api.crossref.org", NF), ("doi.org/api/handles", handle)])
        r = await resolve_reference(net.client, store(), ref(doi="10.9999/nothing"))
        assert r.found == "not_found"


async def test_datacite_doi_missing_from_registries_is_unresolved():
    net = Net([("api.openalex.org", NF), ("api.crossref.org", NF), ("doi.org/api/handles", ok("doi_handle_found"))])
    r = await resolve_reference(net.client, store(), ref(doi="10.5281/zenodo.123"))
    assert r.found == "unresolved" and r.doi == "10.5281/zenodo.123"


async def test_handle_error_is_unresolved():
    net = Net([("api.openalex.org", NF), ("api.crossref.org", NF), ("doi.org/api/handles", E503)])
    assert (await resolve_reference(net.client, store(), ref(doi="10.9999/x"))).found == "unresolved"


async def test_handle_odd_response_is_unresolved():
    net = Net([("api.openalex.org", NF), ("api.crossref.org", NF),
               ("doi.org/api/handles", httpx.Response(200, json={"responseCode": 200}))])
    assert (await resolve_reference(net.client, store(), ref(doi="10.9999/x"))).found == "unresolved"


async def test_openalex_503_then_crossref_404_is_unresolved_and_skips_handle():
    net = Net([("api.openalex.org", E503), ("api.crossref.org", NF)])
    r = await resolve_reference(net.client, store(), ref(doi="10.1234/x"))
    assert r.found == "unresolved"
    assert not any("handles" in c for c in net.calls)


async def test_openalex_503_but_crossref_finds():
    net = Net([("api.openalex.org", E503), ("api.crossref.org", ok("crossref_work"))])
    assert (await resolve_reference(net.client, store(), ref(doi="10.1234/x"))).found == "found"


async def test_pmid_to_doi_found():
    net = Net([NO_PMID, ("idconv", ok("pubmed_idconv")),
               ("api.openalex.org/works/doi:10.1234/abc.2020.1", ok("openalex_work"))])
    r = await resolve_reference(net.client, store(), ref(pmid="31452104"))
    assert r.found == "found" and r.doi == "10.1234/abc.2020.1"
    assert "tool=topple" in net.calls[1]


async def test_pmid_idconv_email_param(monkeypatch):
    monkeypatch.setenv("CONTACT_EMAIL", "me@example.org")
    get_settings.cache_clear()
    net = Net([NO_PMID, ("idconv", ok("pubmed_idconv")), ("api.openalex.org", ok("openalex_work"))])
    await resolve_reference(net.client, store(), ref(pmid="31452104"))
    assert "email=me%40example.org" in net.calls[1]


async def test_pmid_error_record_is_not_found():
    body = {"status": "ok", "records": [{"pmid": "1", "status": "error", "errmsg": "invalid article id"}]}
    net = Net([NO_PMID, ("idconv", httpx.Response(200, json=body))])
    assert (await resolve_reference(net.client, store(), ref(pmid="1"))).found == "not_found"


async def test_pmid_without_doi_or_upstream_error_is_unresolved():
    body = {"status": "ok", "records": [{"pmid": "2"}]}
    net = Net([NO_PMID, ("idconv", httpx.Response(200, json=body))])
    assert (await resolve_reference(net.client, store(), ref(pmid="2"))).found == "unresolved"
    net = Net([NO_PMID, ("idconv", E503)])
    assert (await resolve_reference(net.client, store(), ref(pmid="2"))).found == "unresolved"


async def test_pmid_derived_doi_never_not_found():
    net = Net([NO_PMID, ("idconv", ok("pubmed_idconv")), ("api.openalex.org", NF), ("api.crossref.org", NF),
               ("doi.org/api/handles", NF)])
    assert (await resolve_reference(net.client, store(), ref(pmid="31452104"))).found == "unresolved"


TITLE = "Effects of sleep duration on memory consolidation in adults"


async def test_title_match_openalex():
    net = Net([("api.openalex.org/works?", ok("openalex_search"))])
    r = await resolve_reference(net.client, store(), ref(title=TITLE, year=2020, venue="J Sleep"))
    assert r.found == "found" and r.doi == "10.1234/match" and r.openalex_is_retracted is True
    assert r.abstract == "Short abstract."
    assert "publication_year%3A2019-2021" in net.calls[0] or "publication_year:2019-2021" in net.calls[0]


async def test_title_crossref_fallback():
    cr = {"message": {"items": [load("crossref_work")["message"]]}}
    net = Net([("api.openalex.org", httpx.Response(200, json={"results": []})),
               ("api.crossref.org/works?", httpx.Response(200, json=cr))])
    r = await resolve_reference(net.client, store(),
                                ref(title="Sleep duration and memory consolidation in adults", year=2020, venue="J"))
    assert r.found == "found" and r.doi == "10.1234/abc.2020.1"
    assert "rows=3" in net.calls[1]


def poor_net():
    return Net([("api.openalex.org", ok("openalex_search")), ("api.crossref.org", EMPTY_CR)])


async def test_poor_title_match_journal_article_not_found():
    r = await resolve_reference(poor_net().client, store(),
                                ref(title="Quantum gravity of tulips", year=2020, venue="J Odd"))
    assert r.found == "not_found"


async def test_poor_title_match_book_unresolved():
    r = await resolve_reference(poor_net().client, store(),
                                ref(title="Quantum gravity of tulips", year=2020, venue="Press", kind="book"))
    assert r.found == "unresolved"


async def test_journal_missing_venue_or_year_unresolved():
    for kw in ({"venue": None, "year": 2020}, {"venue": "J", "year": None}):
        r = await resolve_reference(poor_net().client, store(), ref(title="Quantum gravity of tulips", **kw))
        assert r.found == "unresolved"


async def test_title_search_upstream_error_unresolved():
    net = Net([("api.openalex.org", E503), ("api.crossref.org", EMPTY_CR)])
    r = await resolve_reference(net.client, store(), ref(title="Quantum gravity of tulips", year=2020, venue="J"))
    assert r.found == "unresolved"


async def test_no_title_no_ids_short_raw_zero_calls():
    net = Net([])
    raw = "Some short raw citation text."
    r = await resolve_reference(net.client, store(), ref(raw=raw))
    assert r.found == "unresolved" and net.calls == []
    assert r.label == raw[:40]


async def test_cache_hit_zero_calls():
    s = store()
    net = Net([("api.openalex.org", ok("openalex_work"))])
    a = await resolve_reference(net.client, s, ref(doi="10.1234/ABC.2020.1"))
    n = len(net.calls)
    b = await resolve_reference(net.client, s, ref(id="cit_9", doi="https://doi.org/10.1234/abc.2020.1"))
    assert len(net.calls) == n and b.found == "found" and b.ref_id == "cit_9" and b.title == a.title


async def test_transient_unresolved_not_cached():
    s = store()
    net = Net([("api.openalex.org", E503), ("api.crossref.org", E503)])
    assert (await resolve_reference(net.client, s, ref(doi="10.1234/x"))).found == "unresolved"
    net2 = Net([("api.openalex.org", ok("openalex_work"))])
    assert (await resolve_reference(net2.client, s, ref(doi="10.1234/x"))).found == "found"


async def test_definite_unresolved_is_cached():
    s = store()
    net = Net([("api.openalex.org", NF), ("api.crossref.org", NF), ("doi.org/api/handles", ok("doi_handle_found"))])
    await resolve_reference(net.client, s, ref(doi="10.5281/z"))
    n = len(net.calls)
    await resolve_reference(net.client, s, ref(doi="10.5281/z"))
    assert len(net.calls) == n


async def test_malformed_payload_never_raises():
    net = Net([("api.openalex.org", httpx.Response(200, json={"abstract_inverted_index": {"a": "bad"}, "title": 5})),
               ("api.crossref.org", NF)])
    r = await resolve_reference(net.client, store(), ref(doi="10.1234/x"))
    assert r.found in ("found", "unresolved")


# ---- fix round 1 ---------------------------------------------------------

SICI = "10.1002/(SICI)1097-0258(19980815/30)17:15/16<1661::AID-SIM968>3.0.CO;2-2"


def test_normalise_doi_cases():
    assert normalise_doi(SICI) == SICI
    assert normalise_doi("https://doi.org/" + SICI + ".") == SICI
    assert normalise_doi("10.1016/S0140-6736(20)30183-5)") == "10.1016/S0140-6736(20)30183-5"
    assert normalise_doi("https://doi.org/10.1234/abc.1?utm_source=x#frag") == "10.1234/abc.1"
    assert normalise_doi("10.1234/ab c.\n1") == "10.1234/abc.1"
    assert normalise_doi("10.1234%2Fabc.1") == "10.1234/abc.1"
    assert normalise_doi('"<doi:10.1234/abc.1>",') == "10.1234/abc.1"
    for bad in ("not a doi", "11.1234/x", "10.12/x", "", "https://example.org/paper"):
        assert normalise_doi(bad) is None


async def test_sici_doi_survives_lookup():
    net = Net([("api.openalex.org/works/doi:", ok("openalex_work"))])
    r = await resolve_reference(net.client, store(), ref(doi=SICI))
    assert r.found == "found"
    # lookups use the lowercased DOI (DOIs are case-insensitive); httpx percent-encodes ':' ';' '<' '>'
    assert unquote(net.calls[0]).endswith("doi:" + SICI.lower())


async def test_percent_encoded_doi_not_double_encoded():
    net = Net([("api.openalex.org/works/doi:", ok("openalex_work"))])
    await resolve_reference(net.client, store(), ref(doi="10.1234%2Fabc.1"))
    assert "doi:10.1234/abc.1" in net.calls[0] and "%25" not in net.calls[0]


async def test_bad_doi_never_not_found_and_falls_back_to_title():
    net = Net([])
    r = await resolve_reference(net.client, store(), ref(doi="garbage text"))
    assert r.found == "unresolved" and net.calls == []
    net = Net([("api.openalex.org/works?", ok("openalex_search"))])
    r = await resolve_reference(net.client, store(), ref(doi="garbage", title=TITLE, year=2020, venue="J"))
    assert r.found == "found" and "doi:" not in net.calls[0]


async def test_pmid_normalised_and_errors():
    net = Net([NO_PMID, ("idconv", ok("pubmed_idconv")), ("api.openalex.org", ok("openalex_work"))])
    await resolve_reference(net.client, store(), ref(pmid=" PMID: 31452104 "))
    assert "ids=31452104" in net.calls[1]
    net = Net([])
    assert (await resolve_reference(net.client, store(), ref(pmid="abc"))).found == "unresolved"
    assert net.calls == []


async def test_pmid_non_invalid_error_and_other_shapes_unresolved():
    bodies = [
        {"status": "ok", "records": [{"pmid": "5", "status": "error", "errmsg": "Identifier not found in PMC"}]},
        {"status": "ok", "records": []},
        {"status": "ok"},
    ]
    for b in bodies:
        net = Net([NO_PMID, ("idconv", httpx.Response(200, json=b))])
        assert (await resolve_reference(net.client, store(), ref(pmid="5"))).found == "unresolved"
    net = Net([NO_PMID, ("idconv", NF)])
    assert (await resolve_reference(net.client, store(), ref(pmid="5"))).found == "unresolved"


async def test_malformed_work_answers_are_unresolved_and_uncached():
    for oa in ({}, {"error": "boom"}):
        s = store()
        net = Net([("api.openalex.org", httpx.Response(200, json=oa)), ("api.crossref.org", NF)])
        assert (await resolve_reference(net.client, s, ref(doi="10.1234/x"))).found == "unresolved"
        assert not any("handles" in c for c in net.calls)
        assert s.cache_get("resolve", "10.1234/x") is None
    net = Net([("api.openalex.org", NF), ("api.crossref.org", httpx.Response(200, json={"status": "ok"}))])
    assert (await resolve_reference(net.client, store(), ref(doi="10.1234/x"))).found == "unresolved"
    assert not any("handles" in c for c in net.calls)


async def test_search_shape_surprises_are_unresolved():
    kw = dict(title="Quantum gravity of tulips", year=2020, venue="J")
    for oa in (NF, httpx.Response(200, json={"meta": {}}), httpx.Response(200, json={"results": {}})):
        net = Net([("api.openalex.org", oa), ("api.crossref.org", EMPTY_CR)])
        assert (await resolve_reference(net.client, store(), ref(**kw))).found == "unresolved"
    for cr in (NF, httpx.Response(200, json={"message": {}}), httpx.Response(200, json={"status": "ok"})):
        net = Net([("api.openalex.org", httpx.Response(200, json={"results": []})), ("api.crossref.org", cr)])
        assert (await resolve_reference(net.client, store(), ref(**kw))).found == "unresolved"


async def test_honest_empty_results_are_not_found():
    net = Net([("api.openalex.org", httpx.Response(200, json={"results": []})), ("api.crossref.org", EMPTY_CR)])
    r = await resolve_reference(net.client, store(), ref(title="Quantum gravity of tulips", year=2020, venue="J"))
    assert r.found == "not_found"


async def test_short_generic_title_zero_calls():
    net = Net([])
    for t in ("Introduction", "Sleep memory in adults", "A b c d"):
        r = await resolve_reference(net.client, store(), ref(title=t, year=2020, venue="J"))
        assert r.found == "unresolved"
    assert net.calls == []


async def test_title_year_mismatch_is_no_match():
    net = Net([("api.openalex.org", ok("openalex_search")), ("api.crossref.org", EMPTY_CR)])
    r = await resolve_reference(net.client, store(), ref(title=TITLE, year=2015, venue="J"))
    assert r.found == "not_found"  # the OpenAlex hit is 2020, the citation says 2015
    cr = {"message": {"items": [load("crossref_work")["message"]]}}
    net = Net([("api.openalex.org", httpx.Response(200, json={"results": []})),
               ("api.crossref.org", httpx.Response(200, json=cr))])
    r = await resolve_reference(net.client, store(),
                                ref(title="Sleep duration and memory consolidation in adults", year=2015, venue="J"))
    assert r.found == "not_found"


async def test_similar_title_boundary_adults_vs_children():
    # "in adults" vs "in children": ratio 0.885 < 0.9, so a different paper is not matched
    body = {"results": [{"id": "W9", "title": "Effects of sleep duration on memory consolidation in children",
                         "publication_year": 2020, "authorships": []}]}
    net = Net([("api.openalex.org", httpx.Response(200, json=body)), ("api.crossref.org", EMPTY_CR)])
    r = await resolve_reference(net.client, store(), ref(title=TITLE, year=2020, venue="J"))
    assert r.found == "not_found"
    # "adult" vs "adults": ratio 0.99, same paper
    body["results"][0]["title"] = "Effects of sleep duration on memory consolidation in adult"
    net = Net([("api.openalex.org", httpx.Response(200, json=body))])
    assert (await resolve_reference(net.client, store(), ref(title=TITLE, year=2020, venue="J"))).found == "found"


async def test_title_cache_key_separates_kinds_and_skips_negative_verdicts():
    s = store()
    kw = dict(title="Quantum gravity of tulips", year=2020, venue="J")
    assert (await resolve_reference(poor_net().client, s, ref(**kw))).found == "not_found"
    n2 = poor_net()
    assert (await resolve_reference(n2.client, s, ref(kind="book", **kw))).found == "unresolved"
    assert n2.calls
    n3 = poor_net()
    await resolve_reference(n3.client, s, ref(**kw))
    assert n3.calls  # not_found is re-evaluated, not served from cache


async def test_title_found_is_cached_and_label_recomputed():
    s = store()
    body = {"results": [{"id": "W9", "title": TITLE, "publication_year": 2020, "authorships": [{"author": None}]}]}
    net = Net([("api.openalex.org", httpx.Response(200, json=body))])
    a = await resolve_reference(net.client, s, ref(title=TITLE, year=2020, venue="J", raw="First raw text of ref one"))
    assert a.found == "found" and a.label == "First raw text of ref one"
    n = len(net.calls)
    b = await resolve_reference(net.client, s, ref(id="cit_2", title=TITLE, year=2020, venue="J",
                                                   raw="Second raw text for ref two"))
    assert len(net.calls) == n and b.label == "Second raw text for ref two"


async def test_null_author_in_work_stays_found():
    w = dict(load("openalex_work"), authorships=[{"author": None}])
    net = Net([("api.openalex.org", httpx.Response(200, json=w))])
    r = await resolve_reference(net.client, store(), ref(doi="10.1234/abc.2020.1"))
    assert r.found == "found" and r.label == ref().raw[:40]


async def test_exact_urls_and_params(monkeypatch):
    monkeypatch.setenv("CONTACT_EMAIL", "me@example.org")
    get_settings.cache_clear()
    reqs = []

    def handler(request):
        reqs.append(request)
        return NF

    client = make_client(httpx.MockTransport(handler))
    await resolve_reference(client, store(), ref(doi="10.1234/zz"))
    assert [str(r.url).split("?")[0] for r in reqs] == [
        "https://api.openalex.org/works/doi:10.1234/zz",
        "https://api.crossref.org/works/10.1234/zz",
        "https://doi.org/api/handles/10.1234/zz",
    ]
    assert reqs[0].url.params["mailto"] == "me@example.org"
    assert reqs[1].url.params["mailto"] == "me@example.org"
    reqs.clear()
    raw = "Alvarez M. Quantum gravity of tulips. J Odd 2020."
    await resolve_reference(client, store(), ref(raw=raw, title="Quantum gravity of tulips", year=2020, venue="J Odd"))
    oa, cr = reqs
    assert oa.url.host == "api.openalex.org" and oa.url.path == "/works"
    assert dict(oa.url.params) == {"search": "Quantum gravity of tulips", "per_page": "5",
                                   "filter": "publication_year:2019-2021", "mailto": "me@example.org"}
    assert cr.url.host == "api.crossref.org" and cr.url.path == "/works"
    assert dict(cr.url.params) == {"query.bibliographic": raw, "rows": "3", "mailto": "me@example.org"}


async def test_403_and_double_429_unresolved():
    for resp in (httpx.Response(403), httpx.Response(429)):
        net = Net([("api.openalex.org", resp), ("api.crossref.org", resp)])
        assert (await resolve_reference(net.client, store(), ref(doi="10.1234/x"))).found == "unresolved"


async def test_crossref_search_error_with_empty_openalex_unresolved():
    net = Net([("api.openalex.org", httpx.Response(200, json={"results": []})), ("api.crossref.org", E503)])
    r = await resolve_reference(net.client, store(), ref(title="Quantum gravity of tulips", year=2020, venue="J"))
    assert r.found == "unresolved"


# ---- a DOI that 404s everywhere falls back to the title (final review I2) --------------------

def dead_doi_net(openalex_search, crossref_search=EMPTY_CR, handle=NF):
    return Net([("api.openalex.org/works/doi:", NF), ("api.crossref.org/works/10.", NF),
                ("doi.org/api/handles", handle), ("api.openalex.org/works?", openalex_search),
                ("api.crossref.org/works?", crossref_search)])


@pytest.mark.parametrize("handle", [NF, ok("doi_handle_missing")])
async def test_typo_doi_with_correct_title_is_found_with_the_matched_doi(handle):
    net = dead_doi_net(ok("openalex_search"), handle=handle)
    r = await resolve_reference(net.client, store(), ref(doi="10.1234/mtach", title=TITLE, year=2020, venue="J Sleep"))
    assert r.found == "found" and r.doi == "10.1234/match"  # the title-matched record's DOI, not the typo
    assert r.title.startswith("Effects of Sleep") and r.label == "Alvarez 2020"
    assert any("search=" in c for c in net.calls)


async def test_bad_doi_and_bad_title_is_still_not_found():
    net = dead_doi_net(ok("openalex_search"))
    r = await resolve_reference(net.client, store(),
                                ref(doi="10.9999/fake", title="Quantum gravity of tulips", year=2020, venue="J Odd"))
    assert r.found == "not_found" and r.doi == "10.9999/fake"


async def test_bad_doi_and_no_title_match_is_not_found_whatever_the_kind():
    net = dead_doi_net(httpx.Response(200, json={"results": []}))
    r = await resolve_reference(net.client, store(),
                                ref(doi="10.9999/fake", title="Quantum gravity of tulips", kind="book"))
    assert r.found == "not_found"  # the DOI and the title agree that nothing exists


@pytest.mark.parametrize("oa,cr", [(E503, EMPTY_CR), (httpx.Response(200, json={"results": []}), E503),
                                   (httpx.Response(200, json={"meta": {}}), EMPTY_CR)])
async def test_registry_trouble_during_the_title_fallback_is_unresolved(oa, cr):
    s = store()
    net = dead_doi_net(oa, cr)
    r = await resolve_reference(net.client, s, ref(doi="10.9999/fake", title="Quantum gravity of tulips",
                                                   year=2020, venue="J"))
    assert r.found == "unresolved"  # never not_found from a partial check
    net2 = dead_doi_net(httpx.Response(200, json={"results": []}))
    r = await resolve_reference(net2.client, s, ref(doi="10.9999/fake", title="Quantum gravity of tulips",
                                                    year=2020, venue="J"))
    assert r.found == "not_found"  # the outage was not cached: the next run checks the title again


async def test_short_title_keeps_not_found_without_a_search():
    net = dead_doi_net(ok("openalex_search"))
    r = await resolve_reference(net.client, store(), ref(doi="10.9999/fake", title="Sleep and memory"))
    assert r.found == "not_found" and not any("search=" in c or "query." in c for c in net.calls)


async def test_invalid_pmid_with_correct_title_is_found():
    body = {"status": "ok", "records": [{"pmid": "1", "status": "error", "errmsg": "invalid article id"}]}
    net = Net([NO_PMID, ("idconv", httpx.Response(200, json=body)), ("api.openalex.org/works?", ok("openalex_search"))])
    r = await resolve_reference(net.client, store(), ref(pmid="1", title=TITLE, year=2020, venue="J"))
    assert r.found == "found" and r.doi == "10.1234/match"
    net = Net([NO_PMID, ("idconv", httpx.Response(200, json=body)), ("api.openalex.org/works?", E503),
               ("api.crossref.org/works?", EMPTY_CR)])
    r = await resolve_reference(net.client, store(), ref(pmid="1", title=TITLE, year=2020, venue="J"))
    assert r.found == "unresolved"


async def test_title_fallback_uses_the_caches():
    s = store()
    kw = dict(doi="10.1234/mtach", title=TITLE, year=2020, venue="J Sleep")
    await resolve_reference(dead_doi_net(ok("openalex_search")).client, s, ref(**kw))
    assert s.cache_get("resolve", "10.1234/mtach")["found"] == "not_found"  # the DOI really is dead
    net = Net([])
    r = await resolve_reference(net.client, s, ref(id="cit_9", **kw))
    assert r.found == "found" and r.doi == "10.1234/match" and r.ref_id == "cit_9" and net.calls == []


# ---- references with no DOI and no extracted title: match on the raw text -------------------

RAW = ("Mehra MR, Desai SS, Ruschitzka F, Patel AN. Hydroxychloroquine or chloroquine with or without "
       "a macrolide for treatment of COVID-19. Lancet. 2020.")


def raw_hit(title, doi="10.1016/s0140-6736(20)31180-6"):
    return httpx.Response(200, json={"message": {"items": [
        {"DOI": doi, "title": [title], "issued": {"date-parts": [[2020]]},
         "author": [{"family": "Mehra"}]}]}})


async def test_raw_only_reference_resolves_when_crossref_title_is_inside_the_raw_text():
    net = Net([("api.crossref.org/works?", raw_hit(
        "Hydroxychloroquine or chloroquine with or without a macrolide for treatment of COVID-19"))])
    r = await resolve_reference(net.client, store(), ref(raw=RAW))
    assert r.found == "found" and r.doi == "10.1016/s0140-6736(20)31180-6"
    assert len(net.calls) == 1


async def test_raw_only_reference_ignores_a_crossref_title_not_in_the_raw_text():
    net = Net([("api.crossref.org/works?", raw_hit("Soil microbiome dynamics under drought stress"))])
    r = await resolve_reference(net.client, store(), ref(raw=RAW))
    assert r.found == "unresolved"


async def test_raw_only_reference_never_claims_not_found():
    net = Net([("api.crossref.org/works?", EMPTY_CR)])
    assert (await resolve_reference(net.client, store(), ref(raw=RAW))).found == "unresolved"


async def test_short_raw_text_makes_no_request():
    net = Net([])
    assert (await resolve_reference(net.client, store(), ref(raw="Smith 2020"))).found == "unresolved"
    assert net.calls == []


# ---- retraction title prefixes -------------------------------------------

POORE = "Microbiome analyses of blood and tissues suggest cancer diagnostic approach"
# Titles and DOIs as Crossref returned them on 2026-12-02 (newline included).
CR_RETRACTED = {"DOI": "10.1038/s41586-020-2095-1", "type": "journal-article",
                "title": ["RETRACTED ARTICLE: Microbiome analyses of blood and tissues suggest cancer\ndiagnostic approach"],
                "issued": {"date-parts": [[2020, 3, 11]]}}
CR_NOTE = {"DOI": "10.1038/s41586-024-07656-x", "type": "journal-article",
           "title": ["Retraction Note: " + POORE], "issued": {"date-parts": [[2024, 6, 26]]}}
OA_NOTHING = httpx.Response(200, json={"results": []})


def cr_items(*items):
    return httpx.Response(200, json={"message": {"items": list(items)}})


def poore(**kw):
    base = dict(raw=f"Poore GD, et al. {POORE}. Nature. 2020;579:567-574.", title=POORE,
                year=2020, venue="Nature")
    base.update(kw)
    return ref(**base)


@pytest.mark.parametrize("prefix", ["RETRACTED ARTICLE: ", "RETRACTED: ", "Retracted article: "])
async def test_title_lookup_matches_a_record_with_a_retracted_prefix(prefix):
    item = dict(CR_RETRACTED, title=[prefix + POORE])
    net = Net([("api.openalex.org", OA_NOTHING), ("api.crossref.org", cr_items(item))])
    r = await resolve_reference(net.client, store(), poore())
    assert (r.found, r.doi) == ("found", "10.1038/s41586-020-2095-1")


async def test_reference_that_prints_the_prefix_matches_a_clean_record():
    item = dict(CR_RETRACTED, title=[POORE])
    net = Net([("api.openalex.org", OA_NOTHING), ("api.crossref.org", cr_items(item))])
    r = await resolve_reference(net.client, store(), poore(title="Retracted article: " + POORE))
    assert r.found == "found"


@pytest.mark.parametrize("year", [2020, None])
async def test_retraction_notice_is_not_taken_as_the_cited_work(year):
    note = dict(CR_NOTE, issued={"date-parts": [[2020]]})  # even when the year would pass
    net = Net([("api.openalex.org", OA_NOTHING), ("api.crossref.org", cr_items(note, CR_RETRACTED))])
    r = await resolve_reference(net.client, store(), poore(year=year))
    assert r.doi == "10.1038/s41586-020-2095-1"


async def test_citing_the_retraction_notice_itself_still_matches_it():
    net = Net([("api.openalex.org", OA_NOTHING), ("api.crossref.org", cr_items(CR_NOTE))])
    r = await resolve_reference(net.client, store(), poore(title="Retraction Note: " + POORE, year=2024))
    assert r.doi == "10.1038/s41586-024-07656-x"


async def test_raw_reference_lookup_ignores_the_retracted_prefix():
    net = Net([("api.crossref.org", cr_items(CR_RETRACTED))])
    r = await resolve_reference(net.client, store(), poore(title=None))
    assert (r.found, r.doi) == ("found", "10.1038/s41586-020-2095-1")


async def test_raw_reference_to_the_notice_is_not_swapped_for_the_article():
    net = Net([("api.crossref.org", cr_items(CR_RETRACTED, CR_NOTE))])
    r = await resolve_reference(net.client, store(), poore(title=None, raw=f"Poore GD, et al. Retraction Note: {POORE}. Nature. 2024."))
    assert r.doi == "10.1038/s41586-024-07656-x"


# ---- "<part>. In: <work>" references --------------------------------------

DATASET = f"Kraken-TCGA-Voom-SNM-likely-contaminants-removed-data. in: {POORE.lower()}"
DATASET_RAW = f"Poore GD, Kopylova E, Zhu Q, et al. {DATASET}. Nature. 2020. ftp://ftp.microbio.me/pub/cancer_microbiome_analysis/."
# First authors as Crossref returned them on 2026-12-03.
BY_POORE = {"author": [{"given": "Gregory D.", "family": "Poore", "sequence": "first"}]}
CR_RETRACTED_BY = dict(CR_RETRACTED, **BY_POORE)
CR_NOTE_BY = dict(CR_NOTE, **BY_POORE)


def part_of(*items, **kw):
    base = dict(raw=DATASET_RAW, title=DATASET)
    base.update(kw)
    net = Net([("api.openalex.org", OA_NOTHING), ("api.crossref.org", cr_items(*items))])
    return net, poore(**base)


@pytest.mark.parametrize("kind", ["other", "journal_article"])
async def test_part_of_a_work_by_the_same_first_author_resolves_to_that_work(kind):
    net, r = part_of(CR_RETRACTED_BY, kind=kind)
    got = await resolve_reference(net.client, store(), r)
    assert (got.found, got.doi, got.label) == ("found", "10.1038/s41586-020-2095-1", "Poore 2020")


async def test_part_of_lookup_accepts_a_printed_reference_number():
    net, r = part_of(CR_RETRACTED_BY, raw="19. " + DATASET_RAW)
    assert (await resolve_reference(net.client, store(), r)).found == "found"


async def test_part_of_lookup_picks_the_work_not_its_retraction_notice():
    net, r = part_of(dict(CR_NOTE_BY, issued={"date-parts": [[2020]]}), CR_RETRACTED_BY)
    assert (await resolve_reference(net.client, store(), r)).doi == "10.1038/s41586-020-2095-1"


@pytest.mark.parametrize("raw", [
    f"Smith J. {DATASET}. Nature. 2020.",              # someone else's "part" of a real paper
    f"Smith J, Poore GD. {DATASET}. Nature. 2020.",    # the real author is not first
    f"Pooreman K. {DATASET}. Nature. 2020.",           # surname only shares a beginning
])
async def test_part_of_lookup_needs_the_same_first_author(raw):
    net, r = part_of(CR_RETRACTED_BY, raw=raw)
    assert (await resolve_reference(net.client, store(), r)).found != "found"


async def test_part_of_lookup_needs_a_registry_author():
    net, r = part_of(CR_RETRACTED)
    assert (await resolve_reference(net.client, store(), r)).found != "found"


async def test_part_of_lookup_needs_the_year_to_agree():
    net, r = part_of(CR_RETRACTED_BY, year=2024)
    assert (await resolve_reference(net.client, store(), r)).found != "found"


@pytest.mark.parametrize("title", [
    f"A follow-up study of {POORE.lower()}",            # quotes a real title, no "In:"
    f"Cancer detection in: {POORE.lower()}",            # "in:" inside a sentence, not after a part's title
    f"Invented dataset. In: {POORE} and other invented things entirely",
])
async def test_a_title_that_only_quotes_a_real_one_is_not_resolved(title):
    net, r = part_of(CR_RETRACTED_BY, title=title, raw=f"Poore GD, et al. {title}. Nature. 2020.")
    assert (await resolve_reference(net.client, store(), r)).found != "found"
