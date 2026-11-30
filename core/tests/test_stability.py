import copy
import json
from pathlib import Path

import pytest

from pydantic import ValidationError

from topple_core.overrides import OverrideError
from topple_core.schema import Graph, GraphError
from topple_core.stability import BlockResult, compute_stability, sinking_sources, state_for

FIX = Path(__file__).resolve().parents[2] / "fixtures/towers"


@pytest.mark.parametrize("path", sorted(FIX.glob("*.json")), ids=lambda p: p.stem)
def test_fixture(path):
    data = json.loads(path.read_text())
    g = Graph.model_validate(data["graph"])
    res = compute_stability(g)
    assert set(res) == {n.id for n in g.nodes}
    for nid, exp in data["expected"].items():
        assert res[nid].state == exp["state"], nid
        if exp["score"] is None:
            assert res[nid].score is None, nid
        else:
            assert res[nid].score == pytest.approx(exp["score"], abs=1e-9), nid
    for nid, ids in data.get("expected_sinking", {}).items():
        assert sinking_sources(g, res, nid) == ids, nid


def test_sinking_fixtures_present():
    have = {p.name for p in FIX.glob("*.json") if "expected_sinking" in json.loads(p.read_text())}
    assert {"mock_tower.json", "overrides.json", "pin_precedence.json", "sinking_dented_chain.json",
            "prototype_ids.json"} <= have


def test_threshold_boundaries():
    assert state_for(0.75) == "stable" and state_for(0.40) == "wobbling" and state_for(0.3999) == "fallen"
    assert state_for(0.75 - 1e-12) == "stable" and state_for(0.4 - 1e-12) == "wobbling"


def _mock() -> dict:
    return copy.deepcopy(json.loads((FIX / "mock_tower.json").read_text())["graph"])


def test_pulled_blocks_score_zero_and_propagate():
    d = _mock()
    d["pulled"] = ["claimB"]
    res = compute_stability(Graph.model_validate(d))
    assert res["claimB"] == BlockResult(0.0, "fallen")
    assert res["con1"] == BlockResult(0.0, "fallen")
    d["pulled"] = ["ref2"]
    assert compute_stability(Graph.model_validate(d))["ref2"] == BlockResult(0.0, "fallen")


def test_citation_without_status_is_rejected():
    d = _mock()
    for n in d["nodes"]:
        if n["id"] == "ref2":
            n["status"] = None
    with pytest.raises(GraphError, match="ref2"):
        compute_stability(Graph.model_validate(d))


@pytest.mark.parametrize("path", sorted((FIX / "reject").glob("*.json")), ids=lambda p: p.stem)
def test_reject_fixture(path):
    data = json.loads(path.read_text())
    assert data["reject"] is True
    with pytest.raises((ValidationError, GraphError, OverrideError)):
        compute_stability(Graph.model_validate(data["graph"]))


def test_reject_fixtures_present():
    names = {p.stem for p in (FIX / "reject").glob("*.json")}
    assert {"pin_value_bool", "unknown_op", "bad_by", "verdict_casing", "status_casing"} <= names

