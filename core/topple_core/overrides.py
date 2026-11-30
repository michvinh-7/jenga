"""Replay of the ordered override list (user and Claude edits) onto a graph."""

from __future__ import annotations

from .schema import Edge, Graph, GraphError, Override, validate_graph

_KINDS = ("cited", "own_data", "not_claim")


class OverrideError(ValueError):
    """An override cannot be applied."""


def _fail(i: int, o: Override, msg: str) -> OverrideError:
    return OverrideError(f"override {i} ({o.model_dump(by_alias=True, exclude_none=True)}): {msg}")


def apply_overrides(g: Graph) -> tuple[Graph, dict[str, float]]:
    """Return (applied view, pins {node_id: score}).

    The applied view has every structural op applied and removed; its `overrides` keeps
    only the `pin` ops (pins are idempotent), so scoring or applying it again gives the
    same result. The input is never mutated and keeps the full override log.
    Raises GraphError if the input graph is invalid, OverrideError if an op cannot apply.
    """
    validate_graph(g)
    out = g.model_copy(deep=True)
    nodes = {n.id: n for n in out.nodes}
    pins: dict[str, float] = {}

    def find_edge(i: int, o: Override) -> Edge:
        if o.edge is None:
            raise _fail(i, o, "requires edge")
        for e in out.edges:
            if (e.from_, e.to) == tuple(o.edge):
                return e
        raise _fail(i, o, f"edge {o.edge[0]}->{o.edge[1]} does not exist")

    def find_node(i: int, o: Override):
        if o.node is None:
            raise _fail(i, o, "requires node")
        if o.node not in nodes:
            raise _fail(i, o, f"node {o.node!r} does not exist")
        return nodes[o.node]

    for i, o in enumerate(g.overrides):
        if o.op == "set_verdict":
            e = find_edge(i, o)
            if o.verdict is None:
                raise _fail(i, o, "requires verdict")
            e.verdict = o.verdict
        elif o.op == "set_role":
            e = find_edge(i, o)
            if o.role is None:
                raise _fail(i, o, "requires role")
            e.role = o.role
        elif o.op == "delete_edge":
            e = find_edge(i, o)
            out.edges.remove(e)
        elif o.op == "add_edge":
            if o.edge is None or o.role is None:
                raise _fail(i, o, "requires edge and role")
            src, dst = o.edge
            if src not in nodes or dst not in nodes:
                raise _fail(i, o, f"edge {src}->{dst} references a missing node")
            if nodes[src].layer == "citation" and o.verdict is None:
                raise _fail(i, o, "an edge from a citation requires a verdict")
            verdict = o.verdict if nodes[src].layer == "citation" else None
            out.edges = [e for e in out.edges if (e.from_, e.to) != (src, dst)]
            out.edges.append(Edge(**{"from": src, "to": dst, "role": o.role, "verdict": verdict}))
        elif o.op == "reclassify":
            n = find_node(i, o)
            if n.layer != "claim":
                raise _fail(i, o, f"reclassify applies only to claims, {n.id!r} is a {n.layer}")
            if o.value not in _KINDS:
                raise _fail(i, o, f"value must be one of {_KINDS}")
            n.kind = o.value
        elif o.op == "exclude":
            find_node(i, o).excluded = True
        elif o.op == "pin":
            find_node(i, o)
            v = o.value
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0.0 <= v <= 1.0:
                raise _fail(i, o, "value must be a number in [0, 1]")
            if not o.reason or not o.reason.strip():
                raise _fail(i, o, "requires a non-empty reason")
            pins[o.node] = float(v)

    out.overrides = [o for o in out.overrides if o.op == "pin"]
    try:
        validate_graph(out)
    except GraphError as exc:
        raise OverrideError(f"overrides produce an invalid graph: {exc}") from exc
    return out, pins
