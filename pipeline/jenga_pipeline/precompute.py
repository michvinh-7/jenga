"""Precompute the demo paper: run the full pipeline once, store it, export it.

    python -m jenga_pipeline.precompute <pdf> --id demo --out web/public/papers/demo.json [--title "..."]

Needs ANTHROPIC_API_KEY (and DATABASE_URL for the store the API serves from).
Uses the demo grading model. Exit codes: 0 ok, 1 the run failed, 2 bad usage/setup.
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
from pathlib import Path

import httpx
from jenga_core.schema import Graph
from jenga_core.stability import compute_stability, sinking_sources

from jenga_pipeline.claude import ClaudeClient, SpendMeter
from jenga_pipeline.config import Settings
from jenga_pipeline.http import make_client
from jenga_pipeline.runner import EventBus, Runner
from jenga_pipeline.store import Store

ID_RE = re.compile(r"(?:p_[A-Za-z0-9_-]{12}|demo)")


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
                      title: str | None, out: Path, force: bool) -> int:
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


def main(argv: list[str] | None = None, *, client: httpx.AsyncClient | None = None) -> int:
    ap = argparse.ArgumentParser(prog="jenga_pipeline.precompute", description=__doc__.split("\n")[0])
    ap.add_argument("pdf", type=Path)
    ap.add_argument("--id", default="demo", dest="paper_id")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--title")
    ap.add_argument("--force", action="store_true", help="replace an existing paper that was not precomputed")
    try:
        args = ap.parse_args(argv)
    except SystemExit as e:  # argparse exits 2 on bad usage (and 0 on --help)
        return int(e.code or 0)
    settings = Settings()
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
            return await _precompute(settings, c, pdf, args.pdf, args.paper_id, args.title, args.out, args.force)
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
