"""A printed PMID is looked up in OpenAlex, so papers outside PubMed Central resolve too."""

import httpx

from topple_pipeline.resolve import resolve_reference

from test_resolve import E503, EMPTY_CR, NF, OA_NOTHING, Net, _fast, ref, store  # noqa: F401

TITLE = "Pharmacokinetics of hydroxychloroquine and chloroquine during treatment of rheumatic diseases"
RAW = f"Furst DE. {TITLE}. Lupus. 1996; 5 Suppl 1:S11-5. PMID: 8803904"
DOI = "10.1177/0961203396005001041"


def work(title=TITLE, year=1996, doi=DOI, **kw):
    return httpx.Response(200, json={"id": "https://openalex.org/W1", "title": title,
                                     "publication_year": year, "doi": f"https://doi.org/{doi}" if doi else None,
                                     "is_retracted": False, **kw})


def not_in_pmc():
    return httpx.Response(200, json={"status": "ok", "records": [
        {"pmid": "8803904", "status": "error", "errmsg": "Identifier not found in PMC"}]})


def furst(**kw):
    base = dict(raw=RAW, pmid="8803904", title=TITLE, year=1996, venue="Lupus")
    base.update(kw)
    return ref(**base)


async def test_pmid_outside_pmc_resolves_through_openalex():
    net = Net([("api.openalex.org/works/pmid:8803904", work()), ("idconv", not_in_pmc())])
    r = await resolve_reference(net.client, store(), furst())
    assert (r.found, r.doi, r.year) == ("found", DOI, 1996)
    assert len(net.calls) == 1


async def test_pmid_without_extracted_title_is_checked_against_the_printed_reference():
    net = Net([("api.openalex.org/works/pmid:", work())])
    r = await resolve_reference(net.client, store(), furst(title=None))
    assert (r.found, r.doi) == ("found", DOI)


async def test_pmid_that_points_at_another_paper_is_not_accepted():
    # one wrong digit is still a real PMID, of an unrelated paper
    net = Net([("api.openalex.org/works/pmid:", work(title="Soil bacteria of the northern tundra", doi="10.1/soil")),
               ("idconv", not_in_pmc()), ("api.openalex.org/works?", OA_NOTHING), ("api.crossref.org", EMPTY_CR)])
    r = await resolve_reference(net.client, store(), furst())
    assert r.found == "unresolved" and r.doi is None


async def test_pmid_match_with_a_wrong_year_is_not_accepted():
    net = Net([("api.openalex.org/works/pmid:", work(year=2015)), ("idconv", not_in_pmc()),
               ("api.openalex.org/works?", OA_NOTHING), ("api.crossref.org", EMPTY_CR)])
    assert (await resolve_reference(net.client, store(), furst())).found == "unresolved"


async def test_unknown_pmid_falls_back_to_the_title():
    hit = httpx.Response(200, json={"results": [work().json()]})
    net = Net([("api.openalex.org/works/pmid:", NF), ("idconv", not_in_pmc()), ("api.openalex.org/works?", hit)])
    r = await resolve_reference(net.client, store(), furst())
    assert (r.found, r.doi) == ("found", DOI)


async def test_unresolved_pmid_keeps_both_reasons_when_the_title_misses_too():
    net = Net([("api.openalex.org/works/pmid:", NF), ("idconv", not_in_pmc()),
               ("api.openalex.org/works?", OA_NOTHING), ("api.crossref.org", EMPTY_CR)])
    r = await resolve_reference(net.client, store(), furst())
    assert r.found == "unresolved"
    assert r.reason == ("PubMed could not convert the PMID (it may not be in PMC); "
                        "no record matches the title either")


async def test_openalex_failure_on_the_pmid_is_not_cached():
    s = store()
    down = Net([("api.openalex.org/works/pmid:", E503), ("idconv", not_in_pmc()),
                ("api.openalex.org/works?", E503), ("api.crossref.org", EMPTY_CR)])
    assert (await resolve_reference(down.client, s, furst())).found == "unresolved"
    up = Net([("api.openalex.org/works/pmid:", work())])
    assert (await resolve_reference(up.client, s, furst())).found == "found"


async def test_pmid_converter_is_called_at_its_current_address():
    # The old www.ncbi.nlm.nih.gov/pmc/utils address redirects, and the client does not follow redirects.
    # This is the answer recorded from the new address on 2026-12-03.
    answer = {"status": "ok", "records": [{"doi": "10.1136/bmjgh-2020-003097", "pmcid": "PMC7722361",
                                           "pmid": 33277297, "requested-id": "33277297"}]}
    net = Net([("api.openalex.org/works/pmid:", NF),
               ("https://pmc.ncbi.nlm.nih.gov/tools/idconv/api/v1/articles/?", httpx.Response(200, json=answer)),
               ("api.openalex.org/works/doi:10.1136/bmjgh-2020-003097", work(doi="10.1136/bmjgh-2020-003097"))])
    r = await resolve_reference(net.client, store(), ref(pmid="33277297"))
    assert (r.found, r.doi) == ("found", "10.1136/bmjgh-2020-003097")
