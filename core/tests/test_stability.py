import copy
import json
from pathlib import Path

import pytest

from jenga_core.schema import Graph
from jenga_core.stability import BlockResult, compute_stability, state_for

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


def test_citation_without_status_is_unresolved():
    d = _mock()
    for n in d["nodes"]:
        if n["id"] == "ref2":
            n["status"] = None
    res = compute_stability(Graph.model_validate(d))
    assert res["ref2"] == BlockResult(None, "unresolved")


def test_overrides_not_yet_supported():
    d = _mock()
    d["overrides"] = [{"op": "exclude", "by": "user", "node": "claimB"}]
    with pytest.raises(NotImplementedError):
        compute_stability(Graph.model_validate(d))
