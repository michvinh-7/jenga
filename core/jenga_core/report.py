"""Markdown stability report served by the API and attached by the Skill."""

from __future__ import annotations

from .constants import GRADE
from .overrides import apply_overrides
from .schema import Graph, Node, Override
from .stability import compute_stability, sinking_sources

_FOOTER = "Scores test the paper's sources, not its own experiments. Graded with {model}."


def _label(n: Node) -> str:
    return (n.text if n.layer != "citation" else n.label) or n.label or n.text or n.id


def _quote_or_notice(evidence: dict | None, notice: dict | None) -> str | None:
    if evidence and evidence.get("quote"):
        return f'"{evidence["quote"]}"'
    if notice and notice.get("notice_url"):
        return str(notice["notice_url"])
    return None


def _source_line(eg: Graph, cid: str) -> str:
    node = next(n for n in eg.nodes if n.id == cid)
    out = [e for e in eg.edges if e.from_ == cid and e.verdict is not None]
    def rank(e):  # weakest grade first; among ties prefer an edge that carries a quote
        grade = GRADE[e.verdict]
        return (1.0 if grade is None else grade, not (e.evidence or {}).get("quote"))

    worst = min(out, key=rank, default=None)
    if node.status and node.status != "ok":
        desc = node.status
    else:
        desc = worst.verdict if worst else (node.status or "unknown")
    line = f"  - {_label(node)} ({cid}) — {desc}"
    extra = _quote_or_notice(worst.evidence if worst else None, node.evidence)
    return f"{line}, {extra}" if extra else line


def _override_line(o: Override) -> str:
    target = f"{o.edge[0]}→{o.edge[1]}" if o.edge else (o.node or "")
    detail = [str(x) for x in (o.value, o.role, o.verdict) if x is not None]
    arrow = f" → {' '.join(detail)}" if detail else ""
    reason = o.reason.strip() if o.reason and o.reason.strip() else "no reason given"
    return f"- {o.op} {target}{arrow} by {o.by}: {reason}"


def render_markdown(g: Graph) -> str:
    results = compute_stability(g)
    eg, _ = apply_overrides(g)
    conclusions = [n for n in eg.nodes if n.layer == "conclusion"]

    lines = [f"# {g.paper.get('title') or 'Untitled paper'}", ""]
    if g.paper.get("doi"):
        lines += [f"DOI: {g.paper['doi']}", ""]
    status = g.integrity.get("status", "clean")
    if status != "clean":
        lines += [f"**Integrity warning:** this paper's text was flagged ({status}).", ""]

    if not conclusions:
        lines += ["No conclusions were found in this paper.", ""]
    else:
        def block(title: str, states: tuple[str, ...], with_sources: bool) -> None:
            lines.append(f"## {title}")
            lines.append("")
            hits = [n for n in conclusions if results[n.id].state in states]
            for n in hits:
                lines.append(f"- {_label(n)} ({n.id})")
                if with_sources:
                    lines.extend(_source_line(eg, c) for c in sinking_sources(g, results, n.id))
            if not hits:
                lines.append("- None")
            lines.append("")

        block("Fallen conclusions", ("fallen",), True)
        block("Wobbling conclusions", ("wobbling",), True)
        block("Unscored", ("unscored", "floating", "unresolved"), False)
        lines += ["## Overrides", ""]
        lines += [_override_line(o) for o in g.overrides] or ["- None"]
        lines.append("")

    lines.append(_FOOTER.format(model=g.model or "an unspecified model"))
    return "\n".join(lines) + "\n"
