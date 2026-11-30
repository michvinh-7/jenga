import asyncio
import os
from datetime import date

import httpx
import pytest
from topple_core.schema import load_graph

from topple_pipeline import http
from topple_pipeline.api import create_app
from topple_pipeline.claude import _today
from topple_pipeline.config import Settings
from topple_pipeline.precompute import main
from topple_pipeline.store import Store, papers

from fakes import World
from pdfs import build_pdf, empty_pdf
from test_runner import many_links, three_refs


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    monkeypatch.setattr(http, "RETRY_DELAY", 0)
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'j.db'}")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-secret-key-xyz")
    monkeypatch.setenv("DAILY_SPEND_CAP_USD", "100")
    monkeypatch.setenv("GRADE_MODEL_DEMO", "claude-demo-model")


def run(tmp_path, *extra, pdf=None, world=None, out="out/demo.json", paper_id="demo"):
    src = tmp_path / "paper.pdf"
    src.write_bytes(pdf if pdf is not None else build_pdf())
    world = world or World(three_refs())
    code = main([str(src), "--id", paper_id, "--out", str(tmp_path / out), *extra], client=world.client())
    return code, tmp_path / out


def store_of(tmp_path):
    return Store(f"sqlite:///{tmp_path / 'j.db'}")


def test_writes_a_loadable_demo_graph_and_stores_it(tmp_path, capsys):
    code, out = run(tmp_path)
    assert code == 0
    g = load_graph(out)  # parent dir was created, schema-valid
    assert g.paper["demo"] is True and g.paper["id"] == "demo"
    text = out.read_text()
    assert '"demo": true' in text and text.endswith("}\n") and "\n  " in text
    row = store_of(tmp_path).get_paper("demo")
    assert row.status == "done" and row.grade_model == "claude-demo-model" and g.model == "claude-demo-model"
    assert row.client_ip == "precompute" and row.source_kind == "pdf"
    assert row.graph.paper["demo"] is True
    summary = capsys.readouterr().out
    assert "Sparse Attention" in summary or "Fake Paper" in summary
    assert "citations" in summary and "claims" in summary and "conclusions" in summary
    assert "sk-ant" not in summary


def test_title_override_applies_to_file_and_store(tmp_path):
    code, out = run(tmp_path, "--title", "My Demo Title")
    assert code == 0
    assert load_graph(out).paper["title"] == "My Demo Title"
    assert store_of(tmp_path).get_paper("demo").graph.paper["title"] == "My Demo Title"


def test_rerun_replaces_the_old_demo_row(tmp_path):
    assert run(tmp_path, "--title", "First")[0] == 0
    code, out = run(tmp_path, "--title", "Second")
    assert code == 0
    assert store_of(tmp_path).get_paper("demo").graph.paper["title"] == "Second"
    assert load_graph(out).paper["title"] == "Second"


def test_summary_lists_fallen_conclusion_with_its_cause(tmp_path, capsys):
    world = World(three_refs())
    world.retracted = {"10.1001/b"}
    code, _ = run(tmp_path, world=world)
    assert code == 0
    out = capsys.readouterr().out
    assert "FALLEN" in out and "Coffee should be avoided." in out
    assert "sunk by: " in out and "(Smith 2020)" in out.split("sunk by: ", 1)[1].splitlines()[0]


def test_parse_failure_exits_1_with_message_on_stderr(tmp_path, capsys):
    code, out = run(tmp_path, pdf=empty_pdf())
    assert code == 1
    err = capsys.readouterr().err
    assert "read any text" in err and "sk-ant" not in err and not out.exists()
    assert store_of(tmp_path).get_paper("demo") is None and all_ids(tmp_path) == []  # nothing left behind


def test_missing_api_key_exits_2(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    code, out = run(tmp_path)
    assert code == 2
    assert "ANTHROPIC_API_KEY is not set" in capsys.readouterr().err
    assert not out.exists()


def test_missing_pdf_exits_2(tmp_path, capsys):
    code = main([str(tmp_path / "nope.pdf"), "--id", "demo", "--out", str(tmp_path / "o.json")])
    assert code == 2 and "nope.pdf" in capsys.readouterr().err


def test_bad_paper_id_exits_2(tmp_path):
    assert run(tmp_path, paper_id="../etc")[0] == 2


async def test_demo_is_served_read_only_by_the_api(tmp_path):
    code, _ = await asyncio.to_thread(run, tmp_path)
    assert code == 0
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'j.db'}", anthropic_api_key="k",
                        upload_dir=str(tmp_path / "up"))
    app = create_app(settings, store_of(tmp_path), World(three_refs()).client())
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            r = await c.get("/papers/demo/graph")
            assert r.status_code == 200 and r.json()["paper"]["demo"] is True
            r = await c.post("/papers/demo/pull", json={"node": "x", "pulled": True})
            assert r.status_code == 403 and r.json()["detail"] == "The demo paper is read-only"


def all_ids(tmp_path):
    from sqlalchemy import select
    st = store_of(tmp_path)
    with st._connect() as c:
        return sorted(c.execute(select(papers.c.id)).scalars())


def test_spend_is_metered(tmp_path):
    assert run(tmp_path)[0] == 0
    assert store_of(tmp_path).spend_on(_today()) > 0


def test_failed_rerun_keeps_the_live_demo_untouched(tmp_path, capsys):
    code, out = run(tmp_path, "--title", "Live")
    assert code == 0
    before_graph = store_of(tmp_path).get_paper("demo").graph.model_dump_json()
    before_file = out.read_bytes()
    code, _ = run(tmp_path, pdf=empty_pdf())
    assert code == 1
    row = store_of(tmp_path).get_paper("demo")
    assert row.status == "done" and row.graph.model_dump_json() == before_graph
    assert out.read_bytes() == before_file
    assert all_ids(tmp_path) == ["demo"]  # the temporary row is gone
    assert capsys.readouterr().err.strip()


def test_ctrl_c_leaves_the_old_demo_and_no_temp_row(tmp_path, monkeypatch, capsys):
    assert run(tmp_path, "--title", "Live")[0] == 0
    before = store_of(tmp_path).get_paper("demo").graph.model_dump_json()

    async def interrupted(self, *a, **k):
        raise KeyboardInterrupt

    monkeypatch.setattr("topple_pipeline.precompute.Runner.run", interrupted)
    assert run(tmp_path, "--title", "New")[0] == 1
    assert store_of(tmp_path).get_paper("demo").graph.model_dump_json() == before
    assert all_ids(tmp_path) == ["demo"]


def test_success_swaps_in_one_row_with_demo_id(tmp_path):
    assert run(tmp_path, "--title", "One")[0] == 0
    assert run(tmp_path, "--title", "Two")[0] == 0
    assert all_ids(tmp_path) == ["demo"]
    g = store_of(tmp_path).get_paper("demo").graph
    assert g.paper["id"] == "demo" and g.paper["demo"] is True and g.paper["title"] == "Two"


def test_refuses_to_replace_a_user_paper_without_force(tmp_path, capsys):
    st = store_of(tmp_path)
    pid = st.create_paper("text", "pasted", "1.2.3.4", "m", paper_id="p_abcdefghijkl")
    code, _ = run(tmp_path, paper_id=pid)
    assert code == 2 and "--force" in capsys.readouterr().err
    assert store_of(tmp_path).get_paper(pid).client_ip == "1.2.3.4"
    code, _ = run(tmp_path, "--force", paper_id=pid)
    assert code == 0
    assert store_of(tmp_path).get_paper(pid).client_ip == "precompute"


def test_out_is_replaced_atomically_even_through_a_symlink(tmp_path):
    victim = tmp_path / "victim.txt"
    victim.write_text("keep me")
    out = tmp_path / "out"
    out.mkdir()
    (out / "demo.json").symlink_to(victim)
    assert run(tmp_path)[0] == 0
    assert victim.read_text() == "keep me"
    assert not (out / "demo.json").is_symlink() and load_graph(out / "demo.json").paper["demo"] is True
    assert os.listdir(out) == ["demo.json"]  # no temp files left behind


def test_unwritable_out_is_a_readable_exit_1_and_keeps_the_demo(tmp_path, capsys):
    assert run(tmp_path, "--title", "Live")[0] == 0
    before = store_of(tmp_path).get_paper("demo").graph.model_dump_json()
    (tmp_path / "blocker").write_text("a file, not a directory")
    code, _ = run(tmp_path, out="blocker/demo.json")
    assert code == 1 and capsys.readouterr().err.strip()
    assert store_of(tmp_path).get_paper("demo").graph.model_dump_json() == before
    assert all_ids(tmp_path) == ["demo"]


def test_database_error_is_a_readable_exit_1(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", "sqlite:////nonexistent-dir/x/j.db")
    code, _ = run(tmp_path)
    err = capsys.readouterr().err
    assert code == 1 and err.strip() and "nonexistent-dir" not in err


# ---- the demo's own cost limits; never hide ungraded links (ruling P57) -----------------------

def test_defaults_grade_everything_and_override_the_public_limits(tmp_path, capsys, monkeypatch):
    from topple_pipeline import precompute as pc
    seen = {}
    real = pc.Runner.__init__

    def spy(self, store, bus, client, claude, settings=None):
        seen.update(budget=settings.run_budget_usd, links=settings.max_graded_links)
        real(self, store, bus, client, claude, settings)

    monkeypatch.setattr(pc.Runner, "__init__", spy)
    monkeypatch.setenv("RUN_BUDGET_USD", "2.00")
    monkeypatch.setenv("MAX_GRADED_LINKS", "200")
    world = World(three_refs())
    code, out = run(tmp_path, world=world)
    assert code == 0 and out.exists() and world.calls.count("grade") == 3
    assert seen == {"budget": 25.0, "links": 400}  # not the server's env values
    assert "Not graded" not in capsys.readouterr().err
    assert Settings().run_budget_usd == 2.0  # the server's settings are untouched


def test_budget_trip_exits_3_and_keeps_the_old_demo(tmp_path, capsys):
    assert run(tmp_path, "--title", "Live")[0] == 0
    before = store_of(tmp_path).get_paper("demo").graph.model_dump_json()
    capsys.readouterr()
    world = World(many_links(3, 1))  # other claims: the first run's cached grades would be free hits
    code, out = run(tmp_path, "--run-budget", "0", world=world, out="new/demo.json")
    assert code == 3 and world.calls.count("grade") == 0
    err = capsys.readouterr().err
    assert "WARNING: 3 links were not graded (run budget reached)" in err and "--run-budget" in err
    assert not out.exists()
    assert store_of(tmp_path).get_paper("demo").graph.model_dump_json() == before
    assert all_ids(tmp_path) == ["demo"]  # the temporary row is gone


def test_max_graded_links_is_passed_through(tmp_path, capsys):
    world = World(three_refs())
    code, out = run(tmp_path, "--max-graded-links", "2", world=world)
    assert code == 3 and world.calls.count("grade") == 2 and not out.exists()
    err = capsys.readouterr().err
    assert "WARNING: 1 links were not graded (graded-link limit reached)" in err and "--max-graded-links" in err
    assert store_of(tmp_path).get_paper("demo") is None


def test_allow_ungraded_promotes_but_still_warns(tmp_path, capsys):
    world = World(three_refs())
    code, out = run(tmp_path, "--max-graded-links", "2", "--allow-ungraded", world=world)
    assert code == 0 and out.exists()
    assert "WARNING: 1 links were not graded" in capsys.readouterr().err
    g = store_of(tmp_path).get_paper("demo").graph
    assert sum((e.evidence or {}).get("reason", "").startswith("Not graded") for e in g.edges) == 1


def test_bad_limit_values_exit_2(tmp_path):
    assert run(tmp_path, "--run-budget", "-1")[0] == 2
    assert run(tmp_path, "--max-graded-links", "-5")[0] == 2
