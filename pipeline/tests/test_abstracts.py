"""Sources whose abstract OpenAlex and Crossref lack are looked up in Europe PMC."""

import asyncio

import httpx
import pytest

from topple_pipeline import resolve
from topple_pipeline.resolve import Resolved, add_abstracts

from test_resolve import E503, Net, _fast  # noqa: F401


def src(doi, abstract=None, found="found", ref_id="cit_1"):
    return Resolved(ref_id, found, doi, "A title", 2020, abstract, "Smith 2020")


def epmc(*records):
    return httpx.Response(200, json={"resultList": {"result": list(records)}})


async def test_missing_abstracts_are_filled_in_one_request():
    a, b, c = src("10.1/a"), src("10.1/b"), src("10.1/b", ref_id="cit_3")
    net = Net([("europepmc", epmc(
        {"doi": "10.1/B", "abstractText": "<h4>Results</h4>Drug &amp; placebo did not differ."},
        {"doi": "10.1/a", "abstractText": "Sleep helps."}))])
    await add_abstracts(net.client, [a, b, c])
    assert a.abstract == "Sleep helps."
    assert b.abstract == c.abstract == "Results Drug & placebo did not differ."
    assert len(net.calls) == 1


async def test_nothing_is_asked_when_no_source_needs_an_abstract():
    kept = src("10.1/a", abstract="Already here.")
    net = Net([])
    await add_abstracts(net.client, [kept, src(None), src("10.1/x", found="unresolved"), src('10.1/q"uote')])
    assert net.calls == [] and kept.abstract == "Already here."


async def test_a_record_for_another_doi_is_ignored():
    a = src("10.1/a")
    net = Net([("europepmc", epmc({"doi": "10.1/other", "abstractText": "Not this paper."},
                                  {"abstractText": "No DOI at all."}))])
    await add_abstracts(net.client, [a])
    assert a.abstract is None


async def test_many_sources_are_asked_about_in_batches():
    many = [src(f"10.1/{i}", ref_id=f"cit_{i}") for i in range(resolve.ABSTRACT_BATCH + 1)]
    net = Net([("europepmc", epmc())])
    await add_abstracts(net.client, many)
    assert len(net.calls) == 2


@pytest.mark.parametrize("answer", [E503, httpx.Response(200, json={"odd": 1}),
                                    httpx.Response(200, json={"resultList": {"result": "no"}})])
async def test_a_failing_lookup_leaves_the_source_as_it_was(answer):
    a = src("10.1/a")
    await add_abstracts(Net([("europepmc", answer)]).client, [a])
    assert a.abstract is None and a.found == "found"


async def test_a_slow_lookup_is_abandoned(monkeypatch):
    monkeypatch.setattr(resolve, "ABSTRACT_BUDGET", 0.05)

    async def stall(request):
        await asyncio.sleep(5)
        return epmc()

    a = src("10.1/a")
    async with httpx.AsyncClient(transport=httpx.MockTransport(stall)) as client:
        await asyncio.wait_for(add_abstracts(client, [a]), 1)
    assert a.abstract is None
