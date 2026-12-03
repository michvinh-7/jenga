"""A source that can't be looked up keeps why, and what was searched for."""

import httpx
import pytest

from topple_pipeline.notices import citation_node
from topple_pipeline.resolve import resolve_reference

from test_resolve import EMPTY_CR, OA_NOTHING, Net, _fast, ref, store  # noqa: F401

RAW = "Furst DE. Pharmacokinetics of an invented compound in invented conditions. Lupus. 1996."
TITLE = "Pharmacokinetics of an invented compound in invented conditions"
NF = httpx.Response(404)
DOWN = httpx.Response(503)


async def lookup(net, **kw):
    base = dict(raw=RAW, title=TITLE, year=1996, venue="Lupus", kind="journal_article")
    base.update(kw)
    return await resolve_reference(net.client, store(), ref(**base))


def nothing():
    return Net([("api.openalex.org", OA_NOTHING), ("api.crossref.org", EMPTY_CR)])


async def test_title_miss_keeps_the_reason_and_what_was_searched():
    n = citation_node(await lookup(nothing()), None)
    assert n.evidence == {
        "lookup_reason": "No record matches the title",
        "reference": RAW,
        "extracted_title": TITLE,
        "extracted_kind": "journal_article",
        "extracted_year": 1996,
    }


async def test_registry_error_names_the_registry_and_status():
    net = Net([("api.openalex.org", DOWN), ("api.crossref.org", EMPTY_CR)])
    r = await lookup(net)
    assert r.found == "unresolved"
    assert r.reason == "Registry error: api.openalex.org answered HTTP 503"


async def test_raw_lookup_miss():
    r = await lookup(nothing(), title=None)
    assert r.reason == "No Crossref title appears in the printed reference"


async def test_raw_lookup_registry_error():
    r = await lookup(Net([("api.crossref.org", DOWN)]), title=None)
    assert r.reason == "Registry error: api.crossref.org answered HTTP 503"


async def test_short_reference():
    r = await lookup(Net([]), title=None, raw="Smith 2020")
    assert r.reason == "No DOI, PMID or usable title, and the reference is too short to search"


async def test_unregistered_doi_with_no_title_match():
    net = Net([("api.openalex.org/works/doi:", NF), ("api.crossref.org/works/10.", NF), ("doi.org/api", NF),
               ("api.openalex.org", OA_NOTHING), ("api.crossref.org", EMPTY_CR)])
    r = await lookup(net, doi="10.1234/nothing")
    assert r.found == "not_found"
    assert r.reason == "The DOI is not registered; no record matches the title either"
    assert citation_node(r, None).evidence["extracted_doi"] == "10.1234/nothing"


async def test_unexpected_failure_names_only_the_error_type():
    r = await lookup(Net([]))  # the fake network raises on any call
    assert r.reason == "Lookup failed (AssertionError)"


async def test_cached_miss_never_carries_another_papers_reference_text():
    s = store()
    net = Net([("api.openalex.org/works/doi:", NF), ("api.crossref.org/works/10.", NF), ("doi.org/api", NF)])
    first = await resolve_reference(net.client, s, ref(raw="First paper's wording.", doi="10.1234/x"))
    calls = len(net.calls)
    second = await resolve_reference(net.client, s, ref(raw="Second paper's wording.", doi="10.1234/x"))
    assert len(net.calls) == calls  # answered from the cache
    assert first.reason == second.reason == "The DOI is not registered"
    assert citation_node(second, None).evidence["reference"] == "Second paper's wording."
    assert "First paper" not in str(s.cache_get("resolve", "10.1234/x"))


async def test_long_reference_is_capped():
    r = await lookup(nothing(), raw="x" * 5000)
    assert len(citation_node(r, None).evidence["reference"]) == 600


async def test_found_source_carries_no_lookup_notes():
    item = {"DOI": "10.1234/y", "title": [TITLE], "issued": {"date-parts": [[1996]]}}
    net = Net([("api.openalex.org", OA_NOTHING),
               ("api.crossref.org", httpx.Response(200, json={"message": {"items": [item]}}))])
    r = await lookup(net)
    assert r.found == "found" and r.reason is None
    assert citation_node(r, None).evidence is None
