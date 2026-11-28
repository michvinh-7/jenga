import asyncio
import logging

import pytest
from jenga_core.constants import HEALTH
from jenga_core.report import render_markdown
from jenga_core.schema import Edge, Graph, Node, parse_graph, validate_graph
from jenga_core.stability import state_for

from jenga_pipeline import http
from jenga_pipeline import runner as runner_mod
from jenga_pipeline.config import Settings
from jenga_pipeline.runner import EventBus, Runner
from jenga_pipeline.store import Store

from fakes import World, claim, conclusion, ref, structure
from pdfs import build_pdf, empty_pdf

STAGES = ["parse", "extract", "resolve", "check", "grade", "score"]
MODEL = "claude-sonnet-5-5"


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(http, "RETRY_DELAY", 0)


def three_refs():
    """R2 is cited centrally by C2 which con_1 rests on; con_2 rests on clean R1/R3."""
    return structure(
        [ref("R1", "10.1001/a"), ref("R2", "10.1001/b"), ref("R3", "10.1001/c")],
        [
            claim("C1", "Sleep helps memory.", [("R1", "central")]),
            claim("C2", "Coffee harms sleep.", [("R2", "central")]),
            claim("C3", "Exercise lifts mood.", [("R3", "central")]),
        ],
        [
            conclusion("K1", "Coffee should be avoided.", [("C2", "central")]),
            conclusion("K2", "Sleep and exercise matter.", [("C1", "central"), ("C3", "central")]),
        ],
    )


class Rig:
    def __init__(self, world: World, ttl: float = 600.0):
        self.world = world
        self.store = Store("sqlite:///:memory:")
        self.bus = EventBus(ttl=ttl)
        self.runner = Runner(self.store, self.bus, world.client(), world.claude(self.store),
                             Settings(extract_model=MODEL))
        self.pid = self.store.create_paper("text", "pasted", None, MODEL)

    async def run(self, source="Sparse Attention\n\nSome body text of the paper.", kind="text"):
        await self.runner.run(self.pid, source, kind, MODEL)

    async def events(self) -> list[dict]:
        return [e async for e in self.bus.subscribe(self.pid)]


def last_graph(events) -> Graph:
    assert events[-1]["type"] == "graph"
    return parse_graph(events[-1]["graph"])


async def test_full_run_events_graph_and_store():
    rig = Rig(World(three_refs()))
    await rig.run()
    events = await rig.events()
    stages = [(e["stage"], e["status"]) for e in events if e["type"] == "stage"]
    assert stages == [(s, st) for s in STAGES for st in ("start", "done")]
    # stage events are in order relative to each other and the graph is last
    assert events[-1]["type"] == "graph"
    assert [e["type"] for e in events].count("graph") == 1
    graph = last_graph(events)
    validate_graph(graph)
    assert graph.model == MODEL
    assert graph.paper == {"id": rig.pid, "title": "Sparse Attention"}
    assert graph.overrides == [] and graph.pulled == []
    assert len([n for n in graph.nodes if n.layer == "citation"]) == 3
    assert len([e for e in graph.edges if e.verdict]) == 3
    assert all(e.verdict == "supported" for e in graph.edges if e.verdict)
    for n in graph.nodes:
        if n.layer == "citation":
            assert n.status == "ok" and n.health == HEALTH["ok"] and n.doi
    row = rig.store.get_paper(rig.pid)
    assert row.status == "done"
    assert row.graph.model_dump(by_alias=True, mode="json", exclude_none=True) == events[-1]["graph"]


async def test_stage_start_precedes_its_events():
    rig = Rig(World(three_refs()))
    await rig.run()
    events = await rig.events()
    idx = {(e["stage"], e["status"]): i for i, e in enumerate(events) if e["type"] == "stage"}
    for i, e in enumerate(events):
        if e["type"] == "edge" and "verdict" in e["edge"]:
            assert idx[("grade", "start")] < i < idx[("grade", "done")]
        if e["type"] == "node" and e["node"]["layer"] == "citation":
            assert idx[("resolve", "start")] < i < idx[("check", "done")]


async def test_retracted_central_citation_makes_conclusion_fall():
    w = World(three_refs())
    w.retracted.add("10.1001/b")
    rig = Rig(w)
    await rig.run()
    graph = last_graph(await rig.events())
    nodes = {n.id: n for n in graph.nodes}
    assert nodes["cit_2"].status == "retracted" and nodes["cit_2"].health == 0.0
    assert nodes["cit_2"].evidence["notice_url"].startswith("https://doi.org/")
    assert state_for(graph.stability["con_1"]) == "fallen"
    assert state_for(graph.stability["con_2"]) == "stable"


async def test_late_subscriber_gets_full_log_ending_in_graph():
    rig = Rig(World(three_refs()))
    await rig.run()
    first = await rig.events()
    second = await rig.events()
    assert first == second
    assert first[0] == {"type": "stage", "stage": "parse", "status": "start"}
    assert first[-1]["type"] == "graph"


async def test_subscriber_joining_mid_run_gets_earlier_then_new_events():
    w = World(three_refs())
    w.delay = 0.03
    rig = Rig(w)
    task = asyncio.create_task(rig.run())
    for _ in range(200):
        await asyncio.sleep(0.01)
        if any(e["type"] == "node" for e in rig.bus._logs.get(rig.pid, [])):
            break
    assert not task.done()
    early = len(rig.bus._logs[rig.pid])
    assert early > 0
    events = await asyncio.wait_for(rig.events(), 10)
    await task
    assert events[0] == {"type": "stage", "stage": "parse", "status": "start"}
    assert events[-1]["type"] == "graph"
    assert events == rig.bus._logs[rig.pid]


async def test_two_concurrent_subscribers_each_get_everything():
    w = World(three_refs())
    w.delay = 0.01
    rig = Rig(w)
    a = asyncio.create_task(rig.events())
    b = asyncio.create_task(rig.events())
    await asyncio.sleep(0)
    await rig.run()
    ea, eb = await asyncio.wait_for(asyncio.gather(a, b), 10)
    assert ea == eb == rig.bus._logs[rig.pid]
    assert ea[-1]["type"] == "graph"


async def test_parse_error_publishes_error_and_fails():
    rig = Rig(World(three_refs()))
    await rig.run(empty_pdf(), "pdf")
    events = await rig.events()
    assert events[-1] == {"type": "error", "stage": "parse", "message": "Couldn't read any text from this PDF"}
    assert [e["type"] for e in events].count("error") == 1
    assert events[-2] == {"type": "stage", "stage": "parse", "status": "start"}
    row = rig.store.get_paper(rig.pid)
    assert row.status == "failed" and row.error_stage == "parse"
    assert row.error_message == "Couldn't read any text from this PDF"


async def test_pdf_source_runs():
    rig = Rig(World(three_refs()))
    await rig.run(build_pdf(), "pdf")
    graph = last_graph(await rig.events())
    assert graph.paper["title"] == "Sparse Attention for Long Documents"


async def test_extract_failure_twice_gives_extract_error():
    w = World(three_refs())
    w.claude_status = 500
    rig = Rig(w)
    await rig.run()
    events = await rig.events()
    assert events[-1] == {"type": "error", "stage": "extract", "message": "Couldn't read this paper's structure"}
    assert rig.store.get_paper(rig.pid).error_stage == "extract"
    assert rig.store.get_paper(rig.pid).status == "failed"


async def test_unresolvable_reference_degrades_to_unresolved():
    w = World(three_refs())
    w.broken.add("10.1001/b")
    rig = Rig(w)
    await rig.run()
    graph = last_graph(await rig.events())
    nodes = {n.id: n for n in graph.nodes}
    assert nodes["cit_2"].status == "unresolved" and nodes["cit_2"].health is None
    assert nodes["cit_1"].status == "ok"
    # its edge exists but cannot be verified (no abstract)
    edge = next(e for e in graph.edges if e.from_ == "cit_2")
    assert edge.verdict == "cant_verify"
    assert rig.store.get_paper(rig.pid).status == "done"


async def test_not_found_reference_still_gets_an_edge():
    w = World(three_refs())
    w.unknown.add("10.1001/c")
    rig = Rig(w)
    await rig.run()
    graph = last_graph(await rig.events())
    assert {n.id: n for n in graph.nodes}["cit_3"].status == "not_found"
    assert next(e for e in graph.edges if e.from_ == "cit_3").verdict == "cant_verify"


async def test_per_item_exception_in_resolve_and_grade_is_isolated(monkeypatch):
    async def boom_resolve(client, store, r):
        if r.id == "cit_1":
            raise RuntimeError("secret-key-xyz")
        return await real_resolve(client, store, r)

    async def boom_grade(claude, store, model, text, resolved):
        if resolved.ref_id == "cit_3":
            raise RuntimeError("secret-key-xyz")
        return await real_grade(claude, store, model, text, resolved)

    real_resolve, real_grade = runner_mod.resolve_reference, runner_mod.grade_edge
    monkeypatch.setattr(runner_mod, "resolve_reference", boom_resolve)
    monkeypatch.setattr(runner_mod, "grade_edge", boom_grade)
    rig = Rig(World(three_refs()))
    await rig.run()
    events = await rig.events()
    graph = last_graph(events)
    nodes = {n.id: n for n in graph.nodes}
    assert nodes["cit_1"].status == "unresolved"
    assert next(e for e in graph.edges if e.from_ == "cit_3").verdict == "cant_verify"
    assert "secret-key-xyz" not in str(events)


async def test_check_failure_keeps_provisional_node(monkeypatch):
    async def boom(*a, **k):
        raise RuntimeError("nope")

    monkeypatch.setattr(runner_mod, "check_notices", boom)
    rig = Rig(World(three_refs()))
    await rig.run()
    graph = last_graph(await rig.events())
    assert all(n.status == "ok" for n in graph.nodes if n.layer == "citation")


@pytest.mark.parametrize("target,stage", [
    ("scan_hidden_text", "parse"),
    ("extract_structure", "extract"),
    ("to_graph_parts", "extract"),
    ("compute_stability", "score"),
])
async def test_unexpected_exception_is_generic_and_names_running_stage(monkeypatch, caplog, target, stage):
    def boom(*a, **k):
        raise RuntimeError("secret-key-xyz")

    async def aboom(*a, **k):
        raise RuntimeError("secret-key-xyz")

    monkeypatch.setattr(runner_mod, target, aboom if target == "extract_structure" else boom)
    rig = Rig(World(three_refs()))
    with caplog.at_level(logging.ERROR):
        await rig.run()
    events = await rig.events()
    assert events[-1] == {"type": "error", "stage": stage,
                          "message": "Something went wrong while checking this paper"}
    assert "secret-key-xyz" not in str(events)
    assert "secret-key-xyz" in caplog.text  # traceback is logged, not sent
    row = rig.store.get_paper(rig.pid)
    assert row.status == "failed" and row.error_stage == stage
    assert "secret-key-xyz" not in (row.error_message or "")


async def test_no_references_paper():
    s = structure([], [claim("C1", "We measured 12%.", kind="own_data")],
                  [conclusion("K1", "It works.", [("C1", "central")])])
    rig = Rig(World(s))
    await rig.run()
    graph = last_graph(await rig.events())
    assert [n.layer for n in graph.nodes] == ["claim", "conclusion"]
    assert [(e.from_, e.to) for e in graph.edges] == [("clm_1", "con_1")]
    assert rig.store.get_paper(rig.pid).status == "done"
    render_markdown(graph)


async def test_no_conclusions_paper():
    s = structure([ref("R1", "10.1001/a")], [claim("C1", "Sleep helps.", [("R1", "central")])], [])
    rig = Rig(World(s))
    await rig.run()
    graph = last_graph(await rig.events())
    assert not [n for n in graph.nodes if n.layer == "conclusion"]
    assert "No conclusions were found in this paper." in render_markdown(graph)
    assert rig.store.get_paper(rig.pid).status == "done"


async def test_unreferenced_citation_is_still_a_node():
    s = structure([ref("R1", "10.1001/a"), ref("R2", "10.1001/b")],
                  [claim("C1", "Sleep helps.", [("R1", "central")])],
                  [conclusion("K1", "Rest.", [("C1", "central")])])
    rig = Rig(World(s))
    await rig.run()
    graph = last_graph(await rig.events())
    assert {n.id for n in graph.nodes if n.layer == "citation"} == {"cit_1", "cit_2"}
    assert not [e for e in graph.edges if e.from_ == "cit_2"]


async def test_doi_source_puts_doi_in_paper():
    rig = Rig(World(three_refs()))
    rig.pid = rig.store.create_paper("doi", "10.5/paper", None, MODEL)
    await rig.run(kind="doi")
    assert last_graph(await rig.events()).paper["doi"] == "10.5/paper"


def replay(events: list[dict]) -> None:
    """Apply node/edge events like the web app: every partial graph must validate."""
    nodes: dict[str, Node] = {}
    edges: dict[tuple[str, str], Edge] = {}
    terminal_seen = False
    for ev in events:
        assert not terminal_seen, "event after a terminal event"
        if ev["type"] in ("graph", "error"):
            terminal_seen = True
        if ev["type"] == "node":
            n = Node.model_validate(ev["node"])
            nodes[n.id] = n
        elif ev["type"] == "edge":
            e = Edge.model_validate(ev["edge"])
            assert e.from_ in nodes and e.to in nodes, "edge before its nodes"
            edges[(e.from_, e.to)] = e
        else:
            continue
        validate_graph(Graph(paper={}, integrity={}, nodes=list(nodes.values()), edges=list(edges.values())))


async def test_p27_replay_every_partial_graph_validates():
    w = World(three_refs())
    w.retracted.add("10.1001/b")   # forces a re-published citation node
    w.broken.add("10.1001/c")      # and an unresolved one
    w.delay = 0.005
    rig = Rig(w)
    await rig.run()
    events = await rig.events()
    assert sum(1 for e in events if e["type"] == "node" and e["node"]["id"] == "cit_2") == 2
    replay(events)
    assert events[-1]["type"] == "graph"
    # the final graph equals what the stream built
    assert len([e for e in events if e["type"] == "edge"]) == len(last_graph(events).edges)


async def test_replay_holds_when_run_fails_late(monkeypatch):
    monkeypatch.setattr(runner_mod, "compute_stability", lambda g: (_ for _ in ()).throw(RuntimeError("x")))
    rig = Rig(World(three_refs()))
    await rig.run()
    events = await rig.events()
    assert events[-1]["type"] == "error"
    replay(events)


async def test_concurrency_bounds():
    refs = [ref(f"R{i}", f"10.1001/r{i}") for i in range(24)]
    claims = [claim(f"C{i}", f"Claim number {i} is true.", [(f"R{i}", "central")]) for i in range(24)]
    s = structure(refs, claims, [conclusion("K1", "All true.", [(f"C{i}", "central") for i in range(24)])])
    w = World(s)
    w.delay = 0.02
    rig = Rig(w)
    await rig.run()
    assert last_graph(await rig.events())
    assert 2 <= w.max_in_flight["resolve"] <= 8
    assert 2 <= w.max_in_flight["check"] <= 8
    assert 2 <= w.max_in_flight["grade"] <= 5


async def test_cancellation_propagates_marks_failed_and_publishes_nothing():
    w = World(three_refs())
    w.delay = 5
    rig = Rig(w)
    task = asyncio.create_task(rig.run())
    for _ in range(200):
        await asyncio.sleep(0.01)
        if w.calls:
            break
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    row = rig.store.get_paper(rig.pid)
    assert row.status == "failed" and row.error_stage == "extract"
    assert row.error_message == "The check was interrupted"
    assert all(e["type"] not in ("error", "graph") for e in rig.bus._logs[rig.pid])


async def test_status_is_running_during_run():
    w = World(three_refs())
    w.delay = 0.05
    rig = Rig(w)
    task = asyncio.create_task(rig.run())
    await asyncio.sleep(0.02)
    assert rig.store.get_paper(rig.pid).status == "running"
    await task


# ---- EventBus ---------------------------------------------------------------

async def test_bus_ignores_publish_after_terminal_and_warns(caplog):
    bus = EventBus()
    bus.publish("p", {"type": "stage", "stage": "parse", "status": "start"})
    bus.publish("p", {"type": "error", "stage": "parse", "message": "bad"})
    with caplog.at_level(logging.WARNING):
        bus.publish("p", {"type": "node", "node": {}})
        bus.publish("p", {"type": "graph", "graph": {}})
    assert "after the terminal event" in caplog.text
    events = [e async for e in bus.subscribe("p")]
    assert [e["type"] for e in events] == ["stage", "error"]


async def test_bus_stops_after_terminal_even_if_log_has_more():
    bus = EventBus()
    bus.publish("p", {"type": "graph", "graph": {}})
    assert [e["type"] async for e in bus.subscribe("p")] == ["graph"]


async def test_bus_close_drops_log_after_ttl():
    bus = EventBus(ttl=0.05)
    bus.publish("p", {"type": "graph", "graph": {}})
    assert bus.has_log("p")
    await asyncio.sleep(0.15)
    assert not bus.has_log("p")


async def test_bus_close_ends_waiting_subscribers():
    bus = EventBus()
    bus.publish("p", {"type": "stage", "stage": "parse", "status": "start"})
    got = []

    async def sub():
        async for e in bus.subscribe("p"):
            got.append(e)

    t = asyncio.create_task(sub())
    await asyncio.sleep(0.01)
    bus.close("p")
    await asyncio.wait_for(t, 1)
    assert len(got) == 1 and not bus.has_log("p")


async def test_bus_keeps_papers_separate():
    bus = EventBus()
    bus.publish("a", {"type": "graph", "graph": {"x": 1}})
    bus.publish("b", {"type": "error", "message": "m"})
    assert [e async for e in bus.subscribe("a")] == [{"type": "graph", "graph": {"x": 1}}]
    assert [e async for e in bus.subscribe("b")] == [{"type": "error", "message": "m"}]
