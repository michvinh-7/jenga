import json
from pathlib import Path

import httpx
import pytest

from jenga_pipeline import http
from jenga_pipeline.config import get_settings
from jenga_pipeline.extract import RefInput
from jenga_pipeline.http import make_client
from jenga_pipeline.resolve import resolve_reference
from jenga_pipeline.store import Store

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
    await resolve_reference(net.client, store(), ref(doi="10.1002/(sici)1097 x#y"))
    assert "10.1002/(sici)1097%20x%23y" in net.calls[0]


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
    net = Net([("idconv", ok("pubmed_idconv")),
               ("api.openalex.org/works/doi:10.1234/abc.2020.1", ok("openalex_work"))])
    r = await resolve_reference(net.client, store(), ref(pmid="31452104"))
    assert r.found == "found" and r.doi == "10.1234/abc.2020.1"
    assert "tool=jenga" in net.calls[0]


async def test_pmid_idconv_email_param(monkeypatch):
    monkeypatch.setenv("CONTACT_EMAIL", "me@example.org")
    get_settings.cache_clear()
    net = Net([("idconv", ok("pubmed_idconv")), ("api.openalex.org", ok("openalex_work"))])
    await resolve_reference(net.client, store(), ref(pmid="31452104"))
    assert "email=me%40example.org" in net.calls[0]


async def test_pmid_error_record_is_not_found():
    body = {"status": "ok", "records": [{"pmid": "1", "status": "error", "errmsg": "invalid article id"}]}
    net = Net([("idconv", httpx.Response(200, json=body))])
    assert (await resolve_reference(net.client, store(), ref(pmid="1"))).found == "not_found"


async def test_pmid_without_doi_or_upstream_error_is_unresolved():
    body = {"status": "ok", "records": [{"pmid": "2"}]}
    net = Net([("idconv", httpx.Response(200, json=body))])
    assert (await resolve_reference(net.client, store(), ref(pmid="2"))).found == "unresolved"
    net = Net([("idconv", E503)])
    assert (await resolve_reference(net.client, store(), ref(pmid="2"))).found == "unresolved"


async def test_pmid_derived_doi_never_not_found():
    net = Net([("idconv", ok("pubmed_idconv")), ("api.openalex.org", NF), ("api.crossref.org", NF),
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


async def test_no_title_no_ids_zero_calls():
    net = Net([])
    raw = "Some long raw citation text here that goes on and on."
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
    r = await resolve_reference(net.client, store(), ref(doi="10.1/x"))
    assert r.found in ("found", "unresolved")
