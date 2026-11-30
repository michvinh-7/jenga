"""Precompute the demo paper: run the full pipeline once, store it, export it.

    python -m topple_pipeline.precompute <pdf> --id demo --out web/public/papers/demo.json [--title "..."]

Needs ANTHROPIC_API_KEY (and DATABASE_URL for the store the API serves from).
Uses the demo grading model, with its own per-run limits (--run-budget, --max-graded-links) that
override the public RUN_BUDGET_USD / MAX_GRADED_LINKS for this command only. If any link is left
"Not graded" the demo is incomplete: nothing is promoted or written (exit 3) unless --allow-ungraded.
Exit codes: 0 ok, 1 the run failed, 2 bad usage/setup, 3 links left ungraded (demo not replaced).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import tempfile
from contextlib import suppress
from dataclasses import replace
from pathlib import Path

import httpx
from topple_core.schema import Graph
from topple_core.stability import compute_stability, sinking_sources

from topple_pipeline.claude import ClaudeClient, SpendMeter
from topple_pipeline.config import Settings
from topple_pipeline.grade import NOT_GRADED_DAILY, NOT_GRADED_LINKS, NOT_GRADED_RUN
from topple_pipeline.http import make_client
from topple_pipeline.runner import EventBus, Runner
from topple_pipeline.store import Store

ID_RE = re.compile(r"(?:p_[A-Za-z0-9_-]{12}|demo)")
DEMO_RUN_BUDGET = 25.0  # USD; Opus grading costs roughly $0.05 per link
DEMO_MAX_GRADED_LINKS = 400
UNGRADED = 3  # exit code: links left "Not graded", demo not replaced
# Which limit a "Not graded" reason means, and what to change.
_TRIPPED = {
    NOT_GRADED_RUN: ("run budget reached", "rerun with a higher --run-budget"),
    NOT_GRADED_LINKS: ("graded-link limit reached", "rerun with a higher --max-graded-links"),
    NOT_GRADED_DAILY: ("daily budget reached", "rerun when the DAILY_SPEND_CAP_USD day has room"),
}


def ungraded_warning(graph: Graph) -> str | None:
    """A loud message when any link was left ungraded by a cost limit, else None."""
    reasons = [(e.evidence or {}).get("reason") or "" for e in graph.edges if e.verdict is not None]
    ungraded = [r for r in reasons if r.startswith("Not graded")]
    if not ungraded:
        return None
    lines = []
    for reason in dict.fromkeys(ungraded):
        what, fix = _TRIPPED.get(reason, (reason, "rerun with higher limits"))
        lines.append(f"WARNING: {ungraded.count(reason)} links were not graded ({what}) "
                     f"— the demo is incomplete; {fix}")
    return "\n".join(lines)


def _err(msg: str) -> None:
    print(msg, file=sys.stderr)


def _label(node) -> str:
    return f"{node.id} ({node.label})" if node.label else node.id


def summarise(graph: Graph) -> str:
    results = compute_stability(graph)
    by_id = {n.id: n for n in graph.nodes}
    count = lambda layer: sum(n.layer == layer for n in graph.nodes)  # noqa: E731
    lines = [
        f"Title: {graph.paper.get('title', '')}",
        f"{count('citation')} citations, {count('claim')} claims, {count('conclusion')} conclusions",
    ]
    for state in ("fallen", "wobbling"):
        for n in graph.nodes:
            r = results.get(n.id)
            if n.layer != "conclusion" or r is None or r.state != state or r.score is None:
                continue
            lines.append(f"{state.upper()}  {r.score:.2f}  {n.text or n.id}")
            causes = [_label(by_id[c]) for c in sinking_sources(graph, results, n.id) if c in by_id]
            if causes:
                lines.append("    sunk by: " + "; ".join(causes))
    return "\n".join(lines)


def _write_atomic(out: Path, text: str) -> None:
    """Write beside the target, then replace it in one step (a symlink at `out` is replaced, not followed)."""
    out.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=out.parent, prefix=f".{out.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, out)
    except BaseException:
        with suppress(OSError):
            os.unlink(tmp)
        raise


async def _precompute(settings: Settings, client: httpx.AsyncClient, pdf: bytes, src: Path, paper_id: str,
                      title: str | None, out: Path, force: bool, allow_ungraded: bool = False) -> int:
    store = Store(settings.database_url)
    existing = store.get_paper(paper_id)
    if existing is not None and existing.client_ip != "precompute" and not force:
        _err(f"{paper_id} is not a precomputed paper; pass --force to replace it")
        return 2
    bus = EventBus()
    claude = ClaudeClient(client, settings.anthropic_api_key or "", SpendMeter(store, settings.daily_spend_cap_usd))
    runner = Runner(store, bus, client, claude, settings)
    # Run under a temporary id so a failed or interrupted run never touches the live row.
    temp_id = store.new_paper_id()
    store.create_paper(source_kind="pdf", source_ref=str(src), client_ip="precompute",
                       grade_model=settings.grade_model_demo, paper_id=temp_id)
    promoted = False
    try:
        await runner.run(temp_id, pdf, "pdf", settings.grade_model_demo)
        bus.close(temp_id)
        row = store.get_paper(temp_id)
        if row is None or row.status != "done" or row.graph is None:
            _err((row.error_message if row else None) or "The run did not finish")
            return 1
        graph = row.graph
        warning = ungraded_warning(graph)
        if warning:
            _err(warning)
            if not allow_ungraded:
                _err(f"Not replacing {paper_id} and not writing {out} (pass --allow-ungraded to keep it anyway)")
                return UNGRADED
        graph.paper["id"] = paper_id
        graph.paper["demo"] = True
        if title:
            graph.paper["title"] = title
        store.save_graph(temp_id, graph)
        data = graph.model_dump(by_alias=True, mode="json", exclude_none=True)
        _write_atomic(out, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        store.promote_paper(temp_id, paper_id)
        promoted = True
    finally:
        if not promoted:
            with suppress(Exception):
                store.delete_paper(temp_id)
    print(summarise(graph))
    print(f"Wrote {out}")
    return 0


PRECOMPUTE_HELP = """\
Run one paper through the whole check and save the result as the demo.

This spends real Claude money (the demo is graded with the strongest model) and
can take several minutes. Your existing demo is only replaced if the run succeeds.
"""

PRECOMPUTE_EXAMPLES = """\
examples:
  topple precompute paper.pdf --out web/public/papers/demo.json
      check paper.pdf and write the demo file the web app ships with
  topple precompute paper.pdf --out demo.json --run-budget 10
      stop spending at $10 for this paper
  topple precompute paper.pdf --out demo.json --allow-ungraded
      accept a demo where some links were left ungraded (it still warns)

then: commit the --out file and redeploy the web app.
To put the demo on the live site as well, run this with DATABASE_URL set to the production database.
Exit codes: 0 ok, 1 the run failed, 2 bad usage or setup, 3 links left ungraded (demo not replaced).
"""


def main(argv: list[str] | None = None, *, client: httpx.AsyncClient | None = None,
         prog: str = "topple_pipeline.precompute") -> int:
    ap = argparse.ArgumentParser(
        prog=prog, description=PRECOMPUTE_HELP, epilog=PRECOMPUTE_EXAMPLES,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pdf", type=Path, help="the paper to check (a PDF file)")
    ap.add_argument("--id", default="demo", dest="paper_id", help="paper id to save as (default: demo)")
    ap.add_argument("--out", type=Path, required=True, help="where to write the demo file, e.g. web/public/papers/demo.json")
    ap.add_argument("--title", help="paper title to show (default: read from the PDF)")
    ap.add_argument("--force", action="store_true", help="replace an existing paper that was not precomputed")
    ap.add_argument("--run-budget", type=float, default=DEMO_RUN_BUDGET, metavar="USD",
                    help=f"Claude spend this run may use (default {DEMO_RUN_BUDGET}); overrides the public "
                         "RUN_BUDGET_USD for this operator-run, Opus-graded demo only. The spend is metered "
                         "into the spend table of DATABASE_URL (production's, when loading the live demo)")
    ap.add_argument("--max-graded-links", type=int, default=DEMO_MAX_GRADED_LINKS, metavar="N",
                    help=f"citation links graded (default {DEMO_MAX_GRADED_LINKS}); overrides the public "
                         "MAX_GRADED_LINKS for this command only")
    ap.add_argument("--allow-ungraded", action="store_true",
                    help="promote and write the demo even if some links were left 'Not graded' (still warns)")
    try:
        args = ap.parse_args(argv)
    except SystemExit as e:  # argparse exits 2 on bad usage (and 0 on --help)
        return int(e.code or 0)
    if not (args.run_budget >= 0 and args.run_budget != float("inf")) or args.max_graded_links < 0:
        _err("--run-budget and --max-graded-links must be zero or more")
        return 2
    # This command's own limits; the server's settings (and the cached get_settings()) are untouched.
    settings = replace(Settings(), run_budget_usd=args.run_budget, max_graded_links=args.max_graded_links)
    if not settings.anthropic_api_key:
        _err("ANTHROPIC_API_KEY is not set")
        return 2
    if not ID_RE.fullmatch(args.paper_id):
        _err("--id must be 'demo' or look like p_ followed by 12 letters, digits, - or _")
        return 2
    try:
        pdf = args.pdf.read_bytes()
    except OSError:
        _err(f"Could not read {args.pdf}")
        return 2
    if not pdf.startswith(b"%PDF-"):
        _err(f"{args.pdf} is not a PDF")
        return 2

    async def go() -> int:
        c = client or make_client()
        try:
            return await _precompute(settings, c, pdf, args.pdf, args.paper_id, args.title, args.out, args.force,
                                     args.allow_ungraded)
        finally:
            if client is None:
                await c.aclose()

    try:
        return asyncio.run(go())
    except KeyboardInterrupt:
        _err("Interrupted; the existing paper was left untouched")
        return 1
    except Exception as e:  # noqa: BLE001 - readable, and never a URL or credential from the message
        detail = f": {e.strerror}" if isinstance(e, OSError) and e.strerror else ""
        _err(f"Could not finish ({type(e).__name__}{detail})")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
