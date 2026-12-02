import httpx
import pytest

from topple_pipeline import eval_candidates as ec
from topple_pipeline import http
from topple_pipeline.http import UpstreamError, make_client


def work(doi, title="A study of something measurable in adults", year=2018, venue="J Test", typ="journal-article"):
    return {"DOI": doi, "title": [title], "container-title": [venue], "type": typ, "ISSN": ["1234-5678"],
            "issued": {"date-parts": [[year]]}, "author": [{"family": "Smith", "given": "Jo"}]}


def test_work_row_needs_title_journal_year_and_article_type():
    row = ec.work_row(work("10.1/ABC"))
    assert row["doi"] == "10.1/abc" and row["raw"].startswith("Smith J. A study of something")
    assert ec.work_row(work("10.1/x", title="Too short")) is None
    assert ec.work_row(work("10.1/x", typ="book-chapter")) is None


async def test_retracted_candidates_keep_retractions_only_and_cap_per_year(monkeypatch):
    monkeypatch.setattr(ec, "PER_YEAR", 3)  # the module default is tuned for big runs; pin the cap this test checks
    notices = {"message": {"items": [
        {"update-to": [{"DOI": f"10.1/r{i}", "type": "retraction"}]} for i in range(5)
    ] + [{"update-to": [{"DOI": "10.1/corr", "type": "correction"}]}]}}

    def handler(request):
        url = str(request.url)
        if "filter=update-type" in url:
            return httpx.Response(200, json=notices)
        doi = url.split("/works/")[1].split("?")[0]
        return httpx.Response(200, json={"message": work(doi, year=2019)})

    async with make_client(httpx.MockTransport(handler)) as c:
        rows = await ec.retracted_candidates(c, 10)
    assert len(rows) == 3  # five retractions, all from 2019, capped at 3 per year
    assert all(r["label"] == "retracted" and r["doi"] != "10.1/corr" for r in rows)


async def test_really_absent_is_false_when_any_registry_knows_the_doi():
    def handler(request):
        url = str(request.url)
        if "api.crossref.org/works/10.9/known" in url:
            return httpx.Response(200, json={"message": work("10.9/known")})
        return httpx.Response(404)

    async with make_client(httpx.MockTransport(handler)) as c:
        assert not await ec.really_absent(c, "10.9/known", "A made up title about nothing in particular")


async def test_really_absent_is_true_when_nothing_matches_and_false_when_a_registry_is_down():
    def empty(request):
        url = str(request.url)
        if "works?" in url:
            return httpx.Response(200, json={"results": [], "message": {"items": []}})
        return httpx.Response(404, json={"responseCode": 100})

    async with make_client(httpx.MockTransport(empty)) as c:
        assert await ec.really_absent(c, "10.9/none", "A made up title about nothing in particular")

    async with make_client(httpx.MockTransport(lambda r: httpx.Response(503))) as c:
        assert not await ec.really_absent(c, None, "A made up title about nothing in particular")


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch):
    monkeypatch.setattr(ec, "PACE", 0)
    monkeypatch.setattr(ec, "BACKOFF", 0)
    monkeypatch.setattr(http, "RETRY_DELAY", 0)


async def test_a_rate_limited_call_is_retried_after_a_pause():
    answers = iter([httpx.Response(429), httpx.Response(429), httpx.Response(429), httpx.Response(429),
                    httpx.Response(200, json={"message": {"items": []}})])
    async with make_client(httpx.MockTransport(lambda r: next(answers))) as c:
        data = await ec._get(c, ec.CROSSREF, {})
    assert data == {"message": {"items": []}}


async def test_a_call_that_keeps_failing_raises_so_a_failure_is_never_read_as_absence():
    async with make_client(httpx.MockTransport(lambda r: httpx.Response(429))) as c:
        with pytest.raises(UpstreamError):
            await ec._get(c, ec.CROSSREF, {})


async def test_a_control_lookup_that_fails_skips_that_paper_only():
    row = {"doi": "10.1/a", "year": 2018, "_issn": "1234-5678"}
    async with make_client(httpx.MockTransport(lambda r: httpx.Response(429))) as c:
        assert await ec.control_for(c, row) is None
