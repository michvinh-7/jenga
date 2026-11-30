import copy
import json
from pathlib import Path

import pytest

from topple_core.overrides import OverrideError, apply_overrides
from topple_core.schema import Graph, Override
from topple_core.stability import compute_stability

FIX = Path(__file__).resolve().parents[2] / "fixtures/towers"
MOCK = json.loads((FIX / "mock_tower.json").read_text())["graph"]


def set_verdict(edge, verdict):
    return Override(op="set_verdict", by="user", edge=edge, verdict=verdict)


def set_role(edge, role):
    return Override(op="set_role", by="user", edge=edge, role=role)


def delete_edge(edge):
    return Override(op="delete_edge", by="user", edge=edge)


def add_edge(src, dst, role, verdict=None):
    return Override(op="add_edge", by="claude", edge=(src, dst), role=role, verdict=verdict)


def reclassify(node, value):
    return Override(op="reclassify", by="user", node=node, value=value)


def exclude(node):
    return Override(op="exclude", by="user", node=node)


def pin(node, value, reason):
    return Override(op="pin", by="user", node=node, value=value, reason=reason)


def with_ops(base, ops):
    d = copy.deepcopy(base)
    d["overrides"] = [o.model_dump(by_alias=True) for o in ops]
    return Graph.model_validate(d)


def score_with(base, ops):
    return compute_stability(with_ops(base, ops))


def test_set_verdict_contradicted():
    r = score_with(MOCK, [set_verdict(("ref2", "claimB"), "contradicted")])
    assert r["claimB"].state == "fallen" and r["con1"].state == "fallen"


def test_pin_propagates():
    r = score_with(MOCK, [pin("ref3", 1.0, "notice was for a different paper")])
    assert r["claimC"].score == 1.0 and r["con2"].state == "stable"


def test_pin_out_of_range():
    with pytest.raises(OverrideError):
        apply_overrides(with_ops(MOCK, [pin("ref3", 1.2, "x")]))


def test_pin_needs_reason():
    with pytest.raises(OverrideError):
        apply_overrides(with_ops(MOCK, [pin("ref3", 0.5, "")]))


def test_flip_role_to_context():
    r = score_with(MOCK, [set_role(("ref3", "claimC"), "context")])
    assert r["claimC"].score == pytest.approx(0.0)


def test_delete_edge_makes_floating():
    r = score_with(MOCK, [delete_edge(("ref3", "claimC"))])
    assert r["claimC"].state == "floating"


def test_add_edge_replaces_existing():
    g, _ = apply_overrides(with_ops(MOCK, [add_edge("ref2", "claimB", "context", "partly")]))
    matches = [e for e in g.edges if (e.from_, e.to) == ("ref2", "claimB")]
    assert len(matches) == 1
    assert matches[0].role == "context" and matches[0].verdict == "partly"


def test_reclassify_own_data():
    r = score_with(MOCK, [reclassify("claimC", "own_data")])
    assert r["claimC"].score == 1.0


def test_reclassify_non_claim_node_raises():
    with pytest.raises(OverrideError, match="reclassify"):
        apply_overrides(with_ops(MOCK, [reclassify("ref2", "own_data")]))


def test_exclude():
    r = score_with(MOCK, [exclude("claimB")])
    assert r["claimB"].state == "excluded" and r["con1"].state == "unscored"


def test_exclude_wins_over_pin():
    r = score_with(MOCK, [pin("claimB", 1.0, "r"), exclude("claimB")])
    assert r["claimB"].state == "excluded" and r["claimB"].score is None


def test_exclude_citation():
    r = score_with(MOCK, [exclude("ref3")])
    assert r["ref3"].state == "excluded"


def test_pin_state_uses_state_for():
    r = score_with(MOCK, [pin("claimC", 0.5, "r")])
    assert r["claimC"].score == 0.5 and r["claimC"].state == "wobbling"


def test_pinned_citation_flows_into_cant_verify_rule():
    ops = [set_verdict(("ref2", "claimB"), "cant_verify"), pin("ref2", 0.5, "r")]
    r = score_with(MOCK, ops)
    assert r["claimB"].score is not None  # pinned 0.5 < 1.0, so the edge counts


def test_input_not_mutated():
    g = with_ops(MOCK, [set_verdict(("ref2", "claimB"), "partly"), delete_edge(("ref3", "claimC")),
                        exclude("con2")])
    before = g.model_dump(by_alias=True)
    g2, _ = apply_overrides(g)
    assert g.model_dump(by_alias=True) == before
    assert g2 is not g and g2.edges is not g.edges


def test_input_not_mutated_on_error():
    g = with_ops(MOCK, [set_verdict(("ref2", "claimB"), "partly"), delete_edge(("nope", "claimC"))])
    before = g.model_dump(by_alias=True)
    with pytest.raises(OverrideError):
        apply_overrides(g)
    assert g.model_dump(by_alias=True) == before


def test_op_on_missing_edge_raises():
    with pytest.raises(OverrideError, match=r"override 0.*set_verdict.*ref2->claimC"):
        apply_overrides(with_ops(MOCK, [set_verdict(("ref2", "claimC"), "partly")]))


def test_missing_required_fields_raise():
    for op in [
        Override(op="set_verdict", by="user", edge=("ref2", "claimB")),
        Override(op="set_role", by="user", edge=("ref2", "claimB")),
        Override(op="exclude", by="user"),
        Override(op="pin", by="user", node="ref3", reason="r"),
        Override(op="reclassify", by="user", node="claimB", value="bogus"),
        Override(op="add_edge", by="user", edge=("ref2", "claimC"), role="central"),
    ]:
        with pytest.raises(OverrideError):
            apply_overrides(with_ops(MOCK, [op]))


def test_add_edge_creating_invalid_graph_raises_override_error():
    with pytest.raises(OverrideError):
        apply_overrides(with_ops(MOCK, [add_edge("con1", "claimB", "central")]))


def test_pins_returned_last_wins():
    _, pins = apply_overrides(with_ops(MOCK, [pin("ref3", 0.2, "a"), pin("ref3", 0.7, "b")]))
    assert pins == {"ref3": 0.7}


def test_applied_view_keeps_only_pins():
    from topple_core.schema import load_graph

    g = load_graph(FIX / "overrides.json")
    applied, _ = apply_overrides(g)
    assert [o.op for o in applied.overrides] == ["pin"]
    assert [o.op for o in g.overrides] == ["set_verdict", "pin"]  # the log stays on the input


@pytest.mark.parametrize("name", ["overrides.json", "pin_precedence.json"])
def test_applied_view_rescores_and_reapplies_identically(name):
    from topple_core.schema import load_graph

    g = load_graph(FIX / name)
    applied, pins = apply_overrides(g)
    assert compute_stability(applied) == compute_stability(g)
    again, pins2 = apply_overrides(applied)
    assert again == applied and pins2 == pins


def test_pin_rejects_bool_at_parse():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Override(op="pin", by="user", node="ref3", value=True, reason="r")


def test_override_rejects_unknown_field():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Override.model_validate({"op": "exclude", "by": "user", "node": "ref3", "note": "x"})


def test_applied_view_with_structural_ops_can_be_scored_again():
    g = with_ops(MOCK, [delete_edge(("ref3", "claimB")), pin("ref3", 0.5, "r")])
    applied, _ = apply_overrides(g)  # replaying delete_edge would fail: the edge is gone
    assert compute_stability(applied) == compute_stability(g)
