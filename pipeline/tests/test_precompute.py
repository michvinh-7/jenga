import asyncio

import httpx
import pytest
from jenga_core.schema import load_graph

from jenga_pipeline import http
from jenga_pipeline.api import create_app
from jenga_pipeline.config import Settings
from jenga_pipeline.precompute import main
from jenga_pipeline.store import Store

from fakes import World
from pdfs import build_pdf, empty_pdf
from test_runner import three_refs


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
    row = store_of(tmp_path).get_paper("demo")
    assert row.status == "failed" and row.error_message and row.error_message in err
    assert "sk-ant" not in err and not out.exists()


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
