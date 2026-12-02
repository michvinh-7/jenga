"""GET /library and POST /library/{id}/open: the shared, searchable list of finished papers."""
import pytest

from topple_pipeline.library import matches, summarize
from topple_pipeline.store import DEMO_ID

from test_api import mock_graph, rig  # noqa: F401  (rig is a fixture)


def finished(rig, kind="doi", ref="10.1234/abc", title="Sleep and memory", pid=None):  # noqa: F811
    g = mock_graph()
    g.paper = {**g.paper, "title": title, **({"doi": ref} if kind == "doi" else {})}
    pid = rig.store.create_paper(kind, ref, "9.9.9.9", "m", paper_id=pid)
    rig.store.save_graph(pid, g)
    rig.store.set_status(pid, "done")
    return pid


def test_matches_needs_every_word_anywhere_in_title_or_doi():
    s = {"title": "Sleep deprivation and memory", "doi": "10.1234/abc"}
    assert matches(s, "") and matches(s, "SLEEP memory") and matches(s, "10.1234")
    assert not matches(s, "sleep cheese")


def test_summarize_counts_layers_and_retractions():
    g = mock_graph()
    out = summarize("p_x", g, "2026-12-01T00:00:00Z")
    assert out["id"] == "p_x" and out["sources"] + out["claims"] + out["conclusions"] == len(g.nodes)
    assert out["retracted"] == sum(1 for n in g.nodes if n.status == "retracted")


async def test_lists_only_finished_doi_papers_and_the_demo(rig):  # noqa: F811
    doi = finished(rig, title="A")
    finished(rig, kind="pdf", ref="a.pdf", title="Private upload")
    finished(rig, kind="text", ref="text:1:x", title="Private text")
    rig.seed("running")  # still being checked: not listed
    rows = (await rig.http.get("/library")).json()
    assert [r["id"] for r in rows] == [doi]
    assert rows[0]["title"] == "A" and rows[0]["doi"] == "10.1234/abc"
    assert "graph" not in rows[0] and "client_ip" not in rows[0]


async def test_search_filters_by_title_and_doi(rig):  # noqa: F811
    a = finished(rig, title="Sleep and memory", ref="10.1/a")
    finished(rig, title="Coffee and focus", ref="10.1/b")
    assert [r["id"] for r in (await rig.http.get("/library", params={"q": "sleep"})).json()] == [a]
    assert [r["id"] for r in (await rig.http.get("/library", params={"q": "10.1/a"})).json()] == [a]
    assert (await rig.http.get("/library", params={"q": "zzz"})).json() == []


async def test_limit_is_bounded(rig):  # noqa: F811
    assert (await rig.http.get("/library", params={"limit": 0})).status_code == 400
    assert (await rig.http.get("/library", params={"limit": 500})).status_code == 400
    assert (await rig.http.get("/library", params={"q": "x" * 300})).status_code == 400


async def test_open_gives_a_private_copy_without_overrides(rig):  # noqa: F811
    pid = finished(rig)
    row = rig.store.get_paper(pid)
    row.graph.pulled = [row.graph.nodes[0].id]
    rig.store.save_graph(pid, row.graph)
    new = (await rig.http.post(f"/library/{pid}/open")).json()["id"]
    assert new != pid
    copy = rig.store.get_paper(new)
    assert copy.status == "done" and copy.source_kind == "copy" and copy.client_ip is None
    assert copy.graph.pulled == [] and copy.graph.overrides == [] and copy.graph.paper["id"] == new
    assert (await rig.http.get(f"/papers/{new}/graph")).status_code == 200
    # editing the copy leaves the library entry alone
    await rig.http.post(f"/papers/{new}/pull", json={"node": row.graph.nodes[0].id, "pulled": True})
    assert rig.store.get_paper(pid).graph.pulled == [row.graph.nodes[0].id]


async def test_copies_are_not_listed_again(rig):  # noqa: F811
    pid = finished(rig)
    await rig.http.post(f"/library/{pid}/open")
    assert [r["id"] for r in (await rig.http.get("/library")).json()] == [pid]


async def test_open_refuses_what_is_not_in_the_library(rig):  # noqa: F811
    private = finished(rig, kind="pdf", ref="a.pdf")
    assert (await rig.http.post(f"/library/{private}/open")).status_code == 404
    assert (await rig.http.post("/library/p_nope00000000/open")).status_code == 404
    assert (await rig.http.post("/library/..%2Fx/open")).status_code in (404, 400)


async def test_opening_the_demo_returns_the_demo_itself(rig):  # noqa: F811
    finished(rig, kind="pdf", ref="demo.pdf", pid=DEMO_ID)
    assert (await rig.http.post(f"/library/{DEMO_ID}/open")).json() == {"id": DEMO_ID}
    assert DEMO_ID in [r["id"] for r in (await rig.http.get("/library")).json()]


async def test_open_is_rate_limited(rig, monkeypatch):  # noqa: F811
    import topple_pipeline.api as api
    monkeypatch.setattr(api, "LIBRARY_OPEN_LIMIT", 2)
    pid = finished(rig)
    codes = [(await rig.http.post(f"/library/{pid}/open")).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


# ---- the owner's view: an admin token also lists uploads --------------------------------------------------

TOKEN = "owner-token-0123456789"


def with_token(rig, token=TOKEN):
    object.__setattr__(rig.settings, "admin_token", token)


def admin(token=TOKEN):
    return {"X-Topple-Admin": token}


async def test_admin_sees_uploads_visitors_do_not(rig):  # noqa: F811
    with_token(rig)
    doi = finished(rig, title="Public DOI paper")
    pdf = finished(rig, kind="pdf", ref="a.pdf", title="My uploaded manuscript")
    rig.seed("running")
    assert [r["id"] for r in (await rig.http.get("/library")).json()] == [doi]
    rows = (await rig.http.get("/library", headers=admin())).json()
    assert {r["id"]: r["source"] for r in rows} == {doi: "doi", pdf: "pdf"}


async def test_admin_can_open_an_upload_as_a_copy_and_copies_are_not_listed(rig):  # noqa: F811
    with_token(rig)
    pdf = finished(rig, kind="pdf", ref="a.pdf")
    assert (await rig.http.post(f"/library/{pdf}/open")).status_code == 404  # a visitor can't
    new = (await rig.http.post(f"/library/{pdf}/open", headers=admin())).json()["id"]
    assert new != pdf and rig.store.get_paper(new).source_kind == "copy"
    ids = [r["id"] for r in (await rig.http.get("/library", headers=admin())).json()]
    assert ids == [pdf]


async def test_a_wrong_token_is_403_and_never_falls_back_to_the_public_view(rig):  # noqa: F811
    with_token(rig)
    finished(rig)
    assert (await rig.http.get("/library", headers=admin("nope"))).status_code == 403
    assert (await rig.http.post("/library/p_nope00000000/open", headers=admin("nope"))).status_code == 403


@pytest.mark.parametrize("configured", [None, "", "short"])
async def test_no_usable_token_on_the_server_means_no_admin(rig, configured):  # noqa: F811
    with_token(rig, configured)
    assert (await rig.http.get("/library", headers=admin("short"))).status_code == 403
    assert (await rig.http.get("/library", headers=admin(""))).status_code == 200  # an empty header is just a visitor


async def test_guessing_the_token_is_rate_limited(rig, monkeypatch):  # noqa: F811
    import topple_pipeline.api as api
    monkeypatch.setattr(api, "ADMIN_MISSES", 3)
    with_token(rig)
    codes = [(await rig.http.get("/library", headers=admin(f"guess-{i}"))).status_code for i in range(5)]
    assert codes == [403, 403, 403, 429, 429]
    assert (await rig.http.get("/library", headers=admin())).status_code == 429  # even the right one waits


async def test_the_admin_header_is_allowed_through_cors(rig):  # noqa: F811
    r = await rig.http.options("/library", headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "GET",
                                                    "Access-Control-Request-Headers": "x-topple-admin"})
    assert r.status_code == 200
    assert "x-topple-admin" in r.headers["access-control-allow-headers"].lower()
