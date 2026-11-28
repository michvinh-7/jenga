"""Weakest-link stability engine (Python reference; ports must match exactly)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from .constants import CONTEXT_DENT, GRADE, HEALTH, STABLE_MIN, WOBBLE_MIN
from .overrides import apply_overrides
from .schema import Graph

State = Literal["stable", "wobbling", "fallen", "unscored", "floating", "unresolved", "excluded"]


@dataclass(frozen=True)
class BlockResult:
    score: float | None
    state: State


def state_for(score: float) -> State:
    s = round(score, 9)
    if s >= STABLE_MIN:
        return "stable"
    if s >= WOBBLE_MIN:
        return "wobbling"
    return "fallen"


def _scored(score: float) -> BlockResult:
    return BlockResult(score, state_for(score))


def compute_stability(g: Graph) -> dict[str, BlockResult]:
    g, pins = apply_overrides(g)
    pulled = set(g.pulled)
    by_id = {n.id: n for n in g.nodes}
    in_edges: dict[str, list] = {n.id: [] for n in g.nodes}
    for e in g.edges:
        in_edges[e.to].append(e)

    res: dict[str, BlockResult] = {}

    # Layer 1: citations.
    for n in g.nodes:
        if n.layer != "citation":
            continue
        if n.excluded:
            res[n.id] = BlockResult(None, "excluded")
            continue
        if n.id in pulled:
            res[n.id] = _scored(0.0)
            continue
        if n.id in pins:
            res[n.id] = _scored(pins[n.id])
            continue
        health = HEALTH.get(n.status) if n.status is not None else None
        res[n.id] = BlockResult(None, "unresolved") if health is None else _scored(health)

    def compute(n) -> BlockResult:
        if n.excluded:
            return BlockResult(None, "excluded")
        if n.layer == "claim" and n.kind == "not_claim":
            return BlockResult(None, "excluded")
        if n.id in pulled:
            return _scored(0.0)
        if n.id in pins:
            return _scored(pins[n.id])
        if n.layer == "claim" and n.kind == "own_data":
            return _scored(1.0)
        edges = in_edges[n.id]
        if n.layer == "claim" and not edges:
            return BlockResult(None, "floating")
        central: list[float] = []
        context: list[float] = []
        for e in edges:
            s_src = res[e.from_].score
            if s_src is None:
                continue
            src = by_id[e.from_]
            if src.layer == "citation":
                if e.verdict == "cant_verify":
                    if round(s_src, 9) == 1.0:
                        continue
                    grade = 1.0  # damaged source always counts
                else:
                    grade = GRADE[e.verdict]
            else:
                grade = 1.0
            (central if e.role == "central" else context).append(grade * s_src)
        had_central = any(e.role == "central" for e in edges)
        if had_central and not central:
            return BlockResult(None, "unscored")
        if not had_central:
            if not context:
                return BlockResult(None, "unscored")
            return _scored(sum(context) / len(context))
        dent = CONTEXT_DENT * (1 - sum(context) / len(context)) if context else 0.0
        return _scored(min(central) * (1 - dent))

    # Layers 2 and 3: claims, then conclusions.
    for layer in ("claim", "conclusion"):
        for n in g.nodes:
            if n.layer == layer:
                res[n.id] = compute(n)
    return res


_TOL = 1e-9


def sinking_edges(g: Graph, results: dict[str, BlockResult], node_id: str) -> list:
    """(citation_id, edge) pairs behind `sinking_sources`: the edge is the one on the walked chain.

    Same rule as `sinking_sources`; sorted by (citation id, claim id), unique.
    """
    return _walk_sinking(g, results, node_id)


def sinking_sources(g: Graph, results: dict[str, BlockResult], node_id: str) -> list[str]:
    """Citation ids that sank `node_id`, sorted ascending and unique.

    Rule: apply overrides, then take the block's included central edges whose
    strength equals the central minimum (within 1e-9); with no central edges, use
    the included context edges at their minimum. A citation source contributes its
    id; a claim source is walked the same way. Exception: when the central minimum
    comes from a healthy source (strength 1.0), blame only the context sources with
    strength < 1.0 (the dent), not the healthy central source. Own-data and pinned
    blocks contribute nothing below themselves (a pinned citation counts as itself).
    Stable, unscored, floating, excluded and pinned blocks, and citations, return [].
    """
    return sorted({c for c, _ in _walk_sinking(g, results, node_id)})


def _walk_sinking(g: Graph, results: dict[str, BlockResult], node_id: str) -> list:
    g, pins = apply_overrides(g)
    pulled = set(g.pulled)
    by_id = {n.id: n for n in g.nodes}
    in_edges: dict[str, list] = {n.id: [] for n in g.nodes}
    for e in g.edges:
        in_edges[e.to].append(e)

    def strength(e) -> float | None:
        s_src = results[e.from_].score
        if s_src is None:
            return None
        if by_id[e.from_].layer == "citation":
            if e.verdict == "cant_verify":
                if round(s_src, 9) == 1.0:
                    return None
                return s_src  # damaged source always counts
            return GRADE[e.verdict] * s_src
        return s_src

    def walk(nid: str) -> dict[tuple[str, str], object]:
        n = by_id[nid]
        r = results[nid]
        if r.state not in ("wobbling", "fallen") or n.layer == "citation":
            return {}
        if nid in pins or nid in pulled or n.excluded:
            return {}
        if n.layer == "claim" and n.kind == "own_data":
            return {}
        central: list[tuple] = []
        context: list[tuple] = []
        for e in in_edges[nid]:
            s = strength(e)
            if s is not None:
                (central if e.role == "central" else context).append((e, s))
        chosen: list[tuple] = []
        if central:
            low = min(s for _, s in central)
            chosen = [(e, s) for e, s in central if s - low <= _TOL]
            if low >= 1.0 - _TOL:  # healthy central: only the context dent sank it
                dented = [(e, s) for e, s in context if s < 1.0 - _TOL]
                chosen = dented or chosen
        elif context:
            low = min(s for _, s in context)
            chosen = [(e, s) for e, s in context if s - low <= _TOL]
        found: dict[tuple[str, str], object] = {}
        for e, _ in chosen:
            if by_id[e.from_].layer == "citation":
                found[(e.from_, e.to)] = e
            else:
                found.update(walk(e.from_))
        return found

    if node_id not in by_id:
        return []
    walked = walk(node_id)
    return [(c, walked[(c, t)]) for c, t in sorted(walked)]
