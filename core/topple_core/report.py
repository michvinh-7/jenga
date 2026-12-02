"""Markdown stability report served by the API and attached by the Skill.

Every value that can come from paper text or the pipeline (titles, block text and labels,
ids, quotes, URLs, integrity status, override targets, values and reasons, model name) goes
through `_safe`, so it cannot open a heading, list item or HTML tag. Only contract enums
(op, by, role, verdict, citation status) and numbers are written as is.
"""

from __future__ import annotations

import re

from .constants import GRADE
from .overrides import apply_overrides
from .schema import Graph, Node, Override
from .stability import compute_stability, sinking_edges

_FOOTER = "Scores test the paper's sources, not its own experiments. Graded with {model}."
_PROBLEM_STATUSES = ("retracted", "concern", "corrected", "not_found", "unresolved")
_MAX = 500
_MD = re.compile(r"([\\#*_\[\]()`|])")  # '>' is escaped as an HTML entity instead


def _safe(text: object) -> str:
    """One line of inert Markdown text: whitespace collapsed, capped at 500 chars, escaped."""
    s = " ".join(str(text).split())
    if len(s) > _MAX:
        s = s[: _MAX - 1] + "…"
    s = s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return _MD.sub(r"\\\1", s)


def _label(n: Node) -> str:
    return _safe((n.text if n.layer != "citation" else n.label) or n.label or n.text or n.id)


def _named(eg: Graph, nid: str) -> str:
    node = next((n for n in eg.nodes if n.id == nid), None)
    return f"{_label(node) if node else _safe(nid)} ({_safe(nid)})"


def _quote_or_notice(evidence: dict | None, notice: dict | None) -> str | None:
    if evidence and evidence.get("quote"):
        return f'"{_safe(evidence["quote"])}"'
    if notice and notice.get("notice_url"):
        return _safe(notice["notice_url"])
    return None


def _source_line(eg: Graph, pins: dict[str, float], cid: str, edges: list) -> str:
    """One line per cause, using the edge(s) on the chain that sank the conclusion."""
    node = next(n for n in eg.nodes if n.id == cid)
    graded = [e for e in edges if e is not None and e.verdict is not None]

    def rank(e):  # weakest grade first; among ties prefer an edge that carries a quote
        grade = GRADE[e.verdict]
        return (1.0 if grade is None else grade, not (e.evidence or {}).get("quote"))

    worst = min(graded, key=rank) if graded else None
    if cid in eg.pulled:
        desc = "pulled by user"
    elif cid in pins:
        desc = f"pinned to {pins[cid]}"
    elif node.status and node.status != "ok":
        desc = node.status
    else:
        desc = worst.verdict if worst else "weak"
    line = f"  - {_named(eg, cid)} — {desc}"
    extra = _quote_or_notice(worst.evidence if worst else None, node.evidence)
    return f"{line}, {extra}" if extra else line


def _override_line(o: Override) -> str:
    target = f"{_safe(o.edge[0])}→{_safe(o.edge[1])}" if o.edge else _safe(o.node or "")
    detail = [_safe(x) for x in (o.value, o.role, o.verdict) if x is not None]
    arrow = f" → {' '.join(detail)}" if detail else ""
    reason = _safe(o.reason) if o.reason and o.reason.strip() else "no reason given"
    return f"- {o.op} {target}{arrow} by {o.by}: {reason}"


def _integrity_flag(integrity: dict) -> str | None:
    status = integrity.get("status")
    if status not in (None, "clean"):
        return str(status)
    if integrity.get("hidden_text"):
        return "hidden_text"
    return None


def render_markdown(g: Graph) -> str:
    results = compute_stability(g)
    eg, pins = apply_overrides(g)
    conclusions = [n for n in eg.nodes if n.layer == "conclusion"]

    lines = [f"# {_safe(g.paper.get('title') or 'Untitled paper')}", ""]
    if g.paper.get("doi"):
        lines += [f"DOI: {_safe(g.paper['doi'])}", ""]
    flag = _integrity_flag(g.integrity)
    if flag is not None:
        lines += [f"**Integrity warning:** this paper's text was flagged ({_safe(flag)}).", ""]

    if eg.pulled:
        lines += ["## Pulled (what-if)", ""]
        lines += [f"- {_named(eg, p)}" for p in dict.fromkeys(eg.pulled)]
        lines.append("")

    if not conclusions:
        lines += ["No conclusions were found in this paper.", ""]
    else:
        def block(title: str, states: tuple[str, ...], with_sources: bool) -> None:
            lines.append(f"## {title}")
            lines.append("")
            hits = [n for n in conclusions if results[n.id].state in states]
            for n in hits:
                lines.append(f"- {_named(eg, n.id)}")
                if with_sources:
                    by_cause: dict[str, list] = {}
                    for cid, e in sinking_edges(g, results, n.id):
                        by_cause.setdefault(cid, []).append(e)
                    lines.extend(_source_line(eg, pins, c, es) for c, es in by_cause.items())
                    if not by_cause:
                        lines.append("  - No single source identified")
            if not hits:
                lines.append("- None")
            lines.append("")

        block("Fallen conclusions", ("fallen",), True)
        block("Wobbling conclusions", ("wobbling",), True)
        block("Unscored", ("unscored", "floating", "unresolved"), False)

    lines += ["## Sources with problems", ""]
    problems = [n for n in eg.nodes if n.layer == "citation" and n.status in _PROBLEM_STATUSES]
    for n in problems:
        line = f"- {_named(eg, n.id)} — {n.status}"
        if n.status == "unresolved":
            line += ", could not be looked up"
        notice = _quote_or_notice(None, n.evidence)
        lines.append(f"{line}, {notice}" if notice else line)
    if not problems:
        lines.append("- None")
    lines.append("")

    lines += ["## Overrides", ""]
    lines += [_override_line(o) for o in g.overrides] or ["- None"]
    lines.append("")

    lines.append(_FOOTER.format(model=_safe(g.model) if g.model else "an unspecified model"))
    return "\n".join(lines) + "\n"
