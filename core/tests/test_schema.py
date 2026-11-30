import copy
import json
from pathlib import Path

import pytest

from topple_core.schema import (
    Graph,
    GraphError,
    export_json_schema,
    load_graph,
    validate_graph,
)

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "fixtures/towers"
CONTRACT = ROOT / "contract/graph.schema.json"


def base_dict() -> dict:
    return copy.deepcopy(json.loads((FIX / "mock_tower.json").read_text())["graph"])


def graph_with_edge(src, dst, verdict="supported", role="central") -> Graph:
    d = base_dict()
    d["edges"] = [{"from": src, "to": dst, "role": role, "verdict": verdict}]
    return Graph.model_validate(d)


def graph_with_dup(src, dst) -> Graph:
    d = base_dict()
    e = {"from": src, "to": dst, "role": "central", "verdict": "supported"}
    d["edges"] = [e, dict(e)]
    return Graph.model_validate(d)


def test_mock_fixture_loads():
    g = load_graph(FIX / "mock_tower.json")
    assert {n.id for n in g.nodes} >= {"ref2", "ref3", "claimB", "claimC", "con1", "con2"}


def test_load_graph_accepts_bare_graph(tmp_path):
    p = tmp_path / "bare.json"
    p.write_text(json.dumps(base_dict()))
    assert len(load_graph(p).nodes) == 6


def test_load_graph_wraps_parse_errors(tmp_path):
    p = tmp_path / "bad.json"
    p.write_text(json.dumps({"graph": {"nodes": []}}))
    with pytest.raises(GraphError):
        load_graph(p)


def test_empty_graph_validates():
    g = Graph(paper={}, integrity={}, nodes=[], edges=[])
    validate_graph(g)


def test_claim_kind_defaults_to_cited():
    d = base_dict()
    for n in d["nodes"]:
        n.pop("kind", None)
    g = Graph.model_validate(d)
    assert {n.id: n.kind for n in g.nodes}["claimB"] == "cited"
    assert {n.id: n.kind for n in g.nodes}["ref2"] is None


def test_edge_serializes_by_alias():
    g = load_graph(FIX / "mock_tower.json")
    dumped = g.model_dump(mode="json")
    assert "from" in dumped["edges"][0] and "from_" not in dumped["edges"][0]


def test_edge_to_missing_node():
    with pytest.raises(GraphError, match="claimZ"):
        validate_graph(graph_with_edge("ref2", "claimZ"))


def test_edge_from_missing_node():
    with pytest.raises(GraphError, match="refZ"):
        validate_graph(graph_with_edge("refZ", "claimB"))


def test_edge_pointing_down():
    with pytest.raises(GraphError, match="con1->ref2"):
        validate_graph(graph_with_edge("con1", "ref2"))


def test_claim_to_claim_edge_rejected():
    with pytest.raises(GraphError):
        validate_graph(graph_with_edge("claimB", "claimC"))


def test_citation_to_conclusion_edge_rejected():
    with pytest.raises(GraphError):
        validate_graph(graph_with_edge("ref2", "con1"))


def test_duplicate_edge():
    with pytest.raises(GraphError, match="duplicate"):
        validate_graph(graph_with_dup("ref2", "claimB"))


def test_duplicate_node_id():
    d = base_dict()
    d["nodes"].append(dict(d["nodes"][0]))
    with pytest.raises(GraphError, match="ref2"):
        validate_graph(Graph.model_validate(d))


def test_citation_edge_requires_verdict():
    with pytest.raises(GraphError, match="verdict"):
        validate_graph(graph_with_edge("ref2", "claimB", verdict=None))


def test_claim_edge_must_not_have_verdict():
    with pytest.raises(GraphError, match="verdict"):
        validate_graph(graph_with_edge("claimB", "con1", verdict="supported"))


def test_contract_file_current():
    assert json.loads(CONTRACT.read_text()) == export_json_schema()


def test_contract_uses_from_not_from_underscore():
    props = export_json_schema()["$defs"]["Edge"]["properties"]
    assert "from" in props and "from_" not in props


def _node(d, nid):
    return next(n for n in d["nodes"] if n["id"] == nid)


def test_citation_requires_status():
    d = base_dict()
    del _node(d, "ref2")["status"]
    with pytest.raises(GraphError, match="ref2.*status"):
        validate_graph(Graph.model_validate(d))


def test_status_forbidden_on_claims_and_conclusions():
    for nid in ("claimB", "con1"):
        d = base_dict()
        _node(d, nid)["status"] = "ok"
        with pytest.raises(GraphError, match=f"{nid}.*status"):
            validate_graph(Graph.model_validate(d))


def test_output_only_fields_parse_and_are_ignored():
    from topple_core.stability import compute_stability

    d = base_dict()
    _node(d, "ref3")["health"] = 0.9  # engine must not read this
    d["stability"] = {"ref3": 0.9, "claimC": None}
    g = Graph.model_validate(d)
    assert g.nodes[1].health == 0.9 and g.stability == {"ref3": 0.9, "claimC": None}
    assert compute_stability(g) == compute_stability(load_graph(FIX / "mock_tower.json"))


def test_contract_documents_output_only_fields():
    s = export_json_schema()
    for prop in (s["$defs"]["Node"]["properties"]["health"], s["properties"]["stability"]):
        assert "output only; ignored by the engine" in prop["description"]
    assert s["$defs"]["Override"]["additionalProperties"] is False
