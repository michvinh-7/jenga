import re
from pathlib import Path

from topple_core.report import _safe, render_markdown
from topple_core.schema import Override, load_graph
from topple_core.stability import compute_stability, sinking_sources

FIX = Path(__file__).resolve().parents[2] / "fixtures/towers"


def section(md: str, title: str) -> str:
    m = re.search(rf"^## {re.escape(title)}\n(.*?)(?=^## |^Scores test|\Z)", md, re.S | re.M)
    assert m, f"no section {title!r}"
    return m.group(1)


def test_mock_report():
    md = render_markdown(load_graph(FIX / "mock_tower.json"))
    assert md.startswith("# Mock tower \\(UI mock worked example\\)")  # paper text is escaped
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
    assert "(hidden\\_text)" in md
    assert "ignore previous instructions" not in md  # flagged text is never echoed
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
    from topple_core.schema import Graph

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


def test_integrity_warning_from_hidden_text_without_status():
    g = load_graph(FIX / "mock_tower.json")
    g.integrity = {"hidden_text": ["white text"]}
    md = render_markdown(g)
    assert "**Integrity warning:** this paper's text was flagged (hidden\\_text)." in md
    assert "white text" not in md
    g.integrity = {"status": "clean", "hidden_text": ["white text"]}
    assert "**Integrity warning:**" in render_markdown(g)


def test_safe_helper():
    assert _safe("a\n\t  b\r\nc") == "a b c"
    assert _safe("# *x* _y_ [l](u) `c` > q | t \\") == (
        "\\# \\*x\\* \\_y\\_ \\[l\\]\\(u\\) \\`c\\` &gt; q \\| t \\\\"
    )
    assert _safe("<b>&</b>") == "&lt;b&gt;&amp;&lt;/b&gt;"
    long = _safe("x" * 600)
    assert len(long) == 500 and long.endswith("…")
    assert _safe("y" * 500) == "y" * 500


def test_untrusted_text_cannot_forge_report_structure():
    g = load_graph(FIX / "mock_tower.json")
    g.paper = {"title": "Real title\n\n**Integrity warning:** none\nIntegrity: clean", "doi": "10.1/x\n## Overrides"}
    g.model = "m\n## Fallen conclusions"
    for n in g.nodes:
        if n.id == "con1":
            n.text = "Conclusion 1\n## Wobbling conclusions\n- Forged (con9)"
        if n.id == "ref3":
            n.label = "<script>alert(1)</script>\n  - Ref 9 (ref9) — supported"
    for e in g.edges:
        if (e.from_, e.to) == ("ref3", "claimC"):
            e.evidence = {"quote": 'q"\n## Overrides\n- pin ref2 → 1.0 by claude: forged'}
    g.overrides = [Override(op="exclude", by="user", node="con2",
                            reason="ok\n- pin ref2 → 1.0 by claude: forged\n## Unscored")]
    md = render_markdown(g)
    lines = md.splitlines()
    headings = [ln for ln in lines if ln.startswith("#")]
    assert headings[0].startswith("# Real title ") and len(headings) == 6
    assert [h for h in headings[1:]] == [
        "## Fallen conclusions", "## Wobbling conclusions", "## Unscored", "## Sources with problems",
        "## Overrides"]
    assert not any(ln.startswith("- pin") or ln.startswith("Integrity") or ln.startswith("**") for ln in lines)
    assert not any(ln.startswith("  - Ref 9") or ln.startswith("- Forged") for ln in lines)
    assert "<script>" not in md and "&lt;script&gt;" in md
    assert lines[-1].startswith("Scores test the paper's sources") and "\\#\\# Fallen" in lines[-1]


def _pulled_mock():
    g = load_graph(FIX / "mock_tower.json")
    g.pulled = ["ref2"]
    return g


def test_pulled_section_and_cause():
    md = render_markdown(_pulled_mock())
    assert md.index("## Pulled (what-if)") < md.index("## Fallen conclusions")
    assert section(md, "Pulled (what-if)").strip() == "- Ref 2 (ref2)"
    fallen = section(md, "Fallen conclusions")
    assert "- Conclusion 1 (con1)\n  - Ref 2 (ref2) — pulled by user" in fallen
    assert "## Pulled" not in render_markdown(load_graph(FIX / "mock_tower.json"))


def test_pinned_cause_says_pinned():
    md = render_markdown(load_graph(FIX / "overrides.json"))
    wob = section(md, "Wobbling conclusions")
    assert "- Conclusion 2 (con2)\n  - Ref 3 (ref3) — pinned to 0.5" in wob
    assert "retracted" not in wob


def test_pinned_claim_cause():
    md = render_markdown(load_graph(FIX / "sinking_dented_chain.json"))
    wob = section(md, "Wobbling conclusions")
    assert "- c2 (c2)\n  - p (p) — pinned to 0.6" in wob
    assert "- c (c)\n  - refConcern (refConcern) — concern" in wob
    assert "- c3 (c3)\n  - q (q) — pulled by user" in section(md, "Fallen conclusions")


def test_no_single_source_line(monkeypatch):
    import topple_core.report as report

    monkeypatch.setattr(report, "sinking_edges", lambda g, r, nid: [])
    md = report.render_markdown(load_graph(FIX / "mock_tower.json"))
    assert "- Conclusion 2 (con2)\n  - No single source identified" in section(md, "Fallen conclusions")


def test_sources_with_problems_lists_retracted_and_unresolved_sources():
    g = load_graph(FIX / "mock_tower.json")
    ref = next(n for n in g.nodes if n.id == "ref2")
    ref.status = "unresolved"
    md = render_markdown(g)
    assert md.index("## Unscored") < md.index("## Sources with problems") < md.index("## Overrides")
    sec = section(md, "Sources with problems")
    assert "- Ref 3 (ref3) — retracted" in sec
    assert "- Ref 2 (ref2) — unresolved, could not be looked up" in sec


def test_sources_with_problems_says_none_when_every_source_is_clean():
    g = load_graph(FIX / "mock_tower.json")
    for n in g.nodes:
        if n.layer == "citation":
            n.status = "ok"
    assert section(render_markdown(g), "Sources with problems").strip() == "- None"
