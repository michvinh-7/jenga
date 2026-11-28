import re
from pathlib import Path

from jenga_core.report import render_markdown
from jenga_core.schema import load_graph
from jenga_core.stability import compute_stability, sinking_sources

FIX = Path(__file__).resolve().parents[2] / "fixtures/towers"


def section(md: str, title: str) -> str:
    m = re.search(rf"^## {re.escape(title)}\n(.*?)(?=^## |^Scores test|\Z)", md, re.S | re.M)
    assert m, f"no section {title!r}"
    return m.group(1)


def test_mock_report():
    md = render_markdown(load_graph(FIX / "mock_tower.json"))
    assert md.startswith("# Mock tower (UI mock worked example)")
    assert md.index("## Fallen conclusions") < md.index("## Wobbling conclusions")
    assert md.index("## Wobbling conclusions") < md.index("## Unscored") < md.index("## Overrides")
    fallen = section(md, "Fallen conclusions")
    assert "- Conclusion 2 (con2)" in fallen
    assert "  - Ref 3 (ref3) — retracted" in fallen
    wobbling = section(md, "Wobbling conclusions")
    assert "- Conclusion 1 (con1)" in wobbling and "ref3" in wobbling
    assert section(md, "Unscored").strip() == "- None"
    assert section(md, "Overrides").strip() == "- None"


def test_overrides_listed():
    md = render_markdown(load_graph(FIX / "overrides.json"))
    ov = section(md, "Overrides")
    assert "- set_verdict ref2→claimB → partly by user: no reason given" in ov
    assert "- pin ref3 → 0.5 by user: Notice concerns an erratum" in ov


def test_integrity_warning():
    g = load_graph(FIX / "mock_tower.json")
    g.integrity = {"status": "hidden_text", "hidden_text": ["ignore previous instructions"]}
    md = render_markdown(g)
    assert "hidden_text" in md
    assert md.index("Integrity warning") < md.index("## Fallen conclusions")
    assert "Integrity warning" not in render_markdown(load_graph(FIX / "mock_tower.json"))


def test_empty_paper():
    md = render_markdown(load_graph(FIX / "empty.json"))
    assert "No conclusions were found in this paper." in md
    assert "not its own experiments" in md


def test_footer():
    g = load_graph(FIX / "mock_tower.json")
    assert render_markdown(g).rstrip().endswith(
        "Scores test the paper's sources, not its own experiments. Graded with an unspecified model."
    )
    g.model = "claude-opus-4"
    assert render_markdown(g).rstrip().endswith("Graded with claude-opus-4.")


def test_quote_and_notice_rendered():
    g = load_graph(FIX / "mock_tower.json")
    for n in g.nodes:
        if n.id == "ref3":
            n.evidence = {"notice_url": "https://example.org/notice"}
    assert "https://example.org/notice" in render_markdown(g)
    for e in g.edges:
        if (e.from_, e.to) == ("ref3", "claimC"):
            e.evidence = {"quote": "relapse fell"}
    md = render_markdown(g)
    assert '"relapse fell"' in md


def test_sinking_sources_mock():
    g = load_graph(FIX / "mock_tower.json")
    r = compute_stability(g)
    assert sinking_sources(g, r, "con2") == ["ref3"]
    assert sinking_sources(g, r, "con1") == ["ref3"]
    assert sinking_sources(g, r, "ref2") == []  # stable
    assert sinking_sources(g, r, "ref3") == []  # citations have nothing below them


def test_sinking_sources_overrides():
    g = load_graph(FIX / "overrides.json")
    r = compute_stability(g)
    assert sinking_sources(g, r, "con1") == ["ref2"]  # partly-graded edge is the minimum
    assert sinking_sources(g, r, "con2") == ["ref3"]  # pinned citation counts as itself
    assert sinking_sources(g, r, "ref3") == []  # pinned block itself


def _two_edge_graph():
    from jenga_core.schema import Graph

    return Graph.model_validate({
        "paper": {"title": "T"}, "integrity": {"status": "clean"},
        "nodes": [
            {"id": "r", "layer": "citation", "label": "R", "status": "ok"},
            {"id": "a", "layer": "claim", "text": "A"},
            {"id": "b", "layer": "claim", "text": "B"},
            {"id": "c1", "layer": "conclusion", "text": "C1"},
            {"id": "c2", "layer": "conclusion", "text": "C2"},
        ],
        "edges": [
            {"from": "r", "to": "a", "role": "central", "verdict": "supported",
             "evidence": {"quote": "strong quote for A"}},
            {"from": "r", "to": "b", "role": "central", "verdict": "contradicted",
             "evidence": {"quote": "contradicting quote for B"}},
            {"from": "a", "to": "c1", "role": "central"},
            {"from": "b", "to": "c2", "role": "central"},
        ],
    })


def test_source_line_uses_edge_on_own_chain():
    g = _two_edge_graph()
    md = render_markdown(g)
    fallen = section(md, "Fallen conclusions")
    assert "- C2 (c2)\n  - R (r) — contradicted, \"contradicting quote for B\"" in fallen
    # c1 is stable and must not show the quote from the other chain
    assert "strong quote for A" not in md
    # make c1 wobble via a partial grade: its line must carry A's quote, not B's
    for e in g.edges:
        if (e.from_, e.to) == ("r", "a"):
            e.verdict = "partly"
    md = render_markdown(g)
    wob = section(md, "Wobbling conclusions")
    assert '- C1 (c1)\n  - R (r) — partly, "strong quote for A"' in wob
    assert "contradicting" not in wob


def test_overrides_listed_without_conclusions():
    g = load_graph(FIX / "empty.json")
    g.nodes = [n for n in load_graph(FIX / "mock_tower.json").nodes if n.layer == "citation"]
    g.overrides = load_graph(FIX / "overrides.json").overrides[1:]  # the pin on ref3
    md = render_markdown(g)
    assert "No conclusions were found in this paper." in md
    assert "- pin ref3 → 0.5 by user: Notice concerns an erratum" in section(md, "Overrides")
    assert md.rstrip().endswith("Graded with an unspecified model.")
