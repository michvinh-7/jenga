"""Accuracy eval: runs the real resolve / notices / grade / hidden-text code on hand-labelled sets.

    python -m jenga_pipeline.eval [--model M] [--edges eval/edges.jsonl] [--citations eval/citations.jsonl]
                                  [--hidden eval/hidden] [--out eval/results.md] [--cache eval/.cache.db]
                                  [--limit N] [--dry-run] [--yes]

Needs ANTHROPIC_API_KEY when there are edges to grade. Exit codes: 0 ok, 1 unexpected failure,
2 bad usage / bad input / missing key / cost gate. See eval/README.md.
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
from dataclasses import dataclass, field
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path
from typing import Callable

import httpx

from jenga_pipeline import grade as grade_mod
from jenga_pipeline.claude import PRICES, ClaudeClient, SpendMeter, _today
from jenga_pipeline.config import Settings
from jenga_pipeline.extract import RefInput
from jenga_pipeline.grade import grade_edge
from jenga_pipeline.hidden import scan_hidden_text
from jenga_pipeline.http import make_client
from jenga_pipeline.notices import check_notices, citation_node
from jenga_pipeline.parse import parse_pdf
from jenga_pipeline.resolve import resolve_reference
from jenga_pipeline.store import Store

FORMAT_VERSION = 1
VERDICTS = ["supported", "partly", "contradicted", "cant_verify"]
CIT_LABELS = ["retracted", "ok", "fabricated"]
EDGE_TOKENS_IN, EDGE_TOKENS_OUT = 1500, 300  # worst-case assumption for the cost estimate
COST_GATE_USD = 2.0
CONCURRENCY = 4
MAX_TEXT = 120
_SECRET = re.compile(r"sk-[A-Za-z0-9_-]{8,}")


class InputError(Exception):
    """Bad usage or bad input; the message is shown to the user."""


def _err(msg: str) -> None:
    print(msg, file=sys.stderr)


def fmt(num: int, den: int) -> str:
    return f"{num}/{den} = {num / den * 100:.1f}%" if den else "n/a (0 items)"


def _safe(text: object, limit: int = MAX_TEXT) -> str:
    s = re.sub(r"\s+", " ", str(text)).strip()
    s = _SECRET.sub("[redacted]", s)
    return s if len(s) <= limit else s[:limit]


# ---- inputs ---------------------------------------------------------------------------------

@dataclass
class EdgeItem:
    claim: str
    doi: str
    label: str


@dataclass
class CitItem:
    raw: str
    doi: str | None
    label: str
    title: str | None = None
    year: int | None = None
    venue: str | None = None
    kind: str = "journal_article"


def _need_str(row: dict, key: str, optional: bool = False) -> str | None:
    v = row.get(key)
    if v is None and optional:
        return None
    if not isinstance(v, str) or not v.strip():
        raise ValueError(f'"{key}" must be a non-empty string')
    return v


def _edge(row: dict) -> EdgeItem:
    label = _need_str(row, "label")
    if label not in VERDICTS:
        raise ValueError(f'"label" must be one of {", ".join(VERDICTS)}')
    return EdgeItem(_need_str(row, "claim"), _need_str(row, "doi"), label)  # type: ignore[arg-type]


def _citation(row: dict) -> CitItem:
    label = _need_str(row, "label")
    if label not in CIT_LABELS:
        raise ValueError(f'"label" must be one of {", ".join(CIT_LABELS)}')
    year = row.get("year")
    if year is not None and (not isinstance(year, int) or isinstance(year, bool)):
        raise ValueError('"year" must be an integer')
    return CitItem(
        raw=_need_str(row, "raw"), doi=_need_str(row, "doi", optional=True), label=label,  # type: ignore[arg-type]
        title=_need_str(row, "title", optional=True), year=year, venue=_need_str(row, "venue", optional=True),
        kind=_need_str(row, "kind", optional=True) or "journal_article",
    )


def load_jsonl(path: Path, build: Callable[[dict], object]) -> list | None:
    """Rows of a JSONL file, or None when the file does not exist. Errors name file:line."""
    if not path.is_file():
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        raise InputError(f"Could not read {path}") from None
    items = []
    for n, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError("each line must be a JSON object")
            items.append(build(row))
        except (ValueError, TypeError) as e:
            raise InputError(f"{path}:{n}: {_safe(e)}") from None
    return items


# ---- results --------------------------------------------------------------------------------

@dataclass
class EdgeResult:
    item: EdgeItem
    predicted: str | None = None
    error: str | None = None


@dataclass
class CitResult:
    item: CitItem
    found: str | None = None
    status: str | None = None
    error: str | None = None


@dataclass
class HidResult:
    path: Path
    group: str
    flagged: bool | None = None
    error: str | None = None


@dataclass
class Run:
    edges: list[EdgeResult] | None = None
    cits: list[CitResult] | None = None
    hidden: list[HidResult] | None = None
    notes: list[str] = field(default_factory=list)
    spend: float = 0.0


def _ref(i: int, c: CitItem) -> RefInput:
    return RefInput(id=f"c{i}", raw=c.raw, doi=c.doi, pmid=None, title=c.title, year=c.year,
                    venue=c.venue, kind=c.kind)


async def _one_edge(i: int, item: EdgeItem, client, claude, store, model) -> EdgeResult:
    try:
        resolved = await resolve_reference(client, store, RefInput(
            id=f"e{i}", raw=item.doi, doi=item.doi, pmid=None, title=None, year=None, venue=None,
            kind="journal_article"))
        if resolved.found == "unresolved":
            return EdgeResult(item, error="reference could not be resolved (registry unavailable or unusable DOI)")
        g = await grade_edge(claude, store, model, item.claim, resolved)
        if g is grade_mod._UNAVAILABLE:
            return EdgeResult(item, error="grading unavailable (Claude call failed)")
        return EdgeResult(item, predicted=g.verdict)
    except Exception as e:  # noqa: BLE001 - one bad item never sinks the run
        return EdgeResult(item, error=f"{type(e).__name__}")


async def _one_cit(i: int, item: CitItem, client, store) -> CitResult:
    try:
        resolved = await resolve_reference(client, store, _ref(i, item))
        notice = None
        if resolved.found == "found" and (resolved.doi or resolved.openalex_is_retracted):
            notice = await check_notices(client, store, resolved.doi or "", resolved.openalex_is_retracted)
        status = citation_node(resolved, notice).status
        if notice is not None and not notice.checked and status == "ok":
            return CitResult(item, error="retraction-notice check unavailable (Crossref unreachable or truncated)")
        return CitResult(item, found=resolved.found, status=status)
    except Exception as e:  # noqa: BLE001
        return CitResult(item, error=f"{type(e).__name__}")


def _scan(path: Path, group: str) -> HidResult:
    try:
        report = scan_hidden_text(parse_pdf(path.read_bytes()))
        return HidResult(path, group, flagged=report["status"] != "clean")
    except Exception as e:  # noqa: BLE001 - ParseError, unreadable file...
        return HidResult(path, group, error=f"{type(e).__name__}: {_safe(e)}")


async def _bounded(coros: list) -> list:
    sem = asyncio.Semaphore(CONCURRENCY)

    async def run(c):
        async with sem:
            return await c

    return list(await asyncio.gather(*(run(c) for c in coros)))


async def _run_all(edges, cits, planted, clean, client, claude, store, model) -> Run:
    run = Run()
    before = claude.meter.store.spend_on(_today()) if claude else 0.0
    if edges is not None:
        run.edges = await _bounded([_one_edge(i, e, client, claude, store, model) for i, e in enumerate(edges)])
    if cits is not None:
        run.cits = await _bounded([_one_cit(i, c, client, store) for i, c in enumerate(cits)])
    if planted is not None or clean is not None:
        run.hidden = [_scan(p, "planted") for p in planted or []] + [_scan(p, "clean") for p in clean or []]
    if claude:
        run.spend = max(0.0, claude.meter.store.spend_on(_today()) - before)
    return run


# ---- report ---------------------------------------------------------------------------------

def _evaluated(results: list, noun: str = "items") -> str:
    bad = sum(r.error is not None for r in results)
    return f"{len(results)} {noun}: {len(results) - bad} evaluated, {bad} errored"


def _errors_block(results: list, describe: Callable) -> list[str]:
    errs = [r for r in results if r.error]
    if not errs:
        return []
    return ["", "### Errors (excluded from every denominator)", ""] + [
        f"- {describe(r)}: {_safe(r.error, 200)}" for r in errs]


def _edge_section(results: list[EdgeResult]) -> list[str]:
    ok = [r for r in results if r.error is None]
    correct = sum(r.predicted == r.item.label for r in ok)
    non_sup = [r for r in ok if r.item.label != "supported"]
    false_sup = sum(r.predicted == "supported" for r in non_sup)
    lines = ["## Edges (claim to cited abstract)", "", _evaluated(results), "",
             f"- Edge accuracy: {fmt(correct, len(ok))}",
             f"- False-Supported rate: {fmt(false_sup, len(non_sup))}"
             " (labelled not supported but graded supported / all labelled not supported)",
             "", "### Confusion matrix (rows = label, columns = predicted)", "",
             "| label \\ predicted | " + " | ".join(VERDICTS) + " |", "|---|" + "---|" * len(VERDICTS)]
    for lab in VERDICTS:
        cells = [str(sum(r.item.label == lab and r.predicted == p for r in ok)) for p in VERDICTS]
        lines.append(f"| {lab} | " + " | ".join(cells) + " |")
    lines += ["", "### Failures", ""]
    wrong = [r for r in ok if r.predicted != r.item.label]
    lines += [f"- `{_safe(r.item.doi)}` label {r.item.label}, predicted {r.predicted}: {_safe(r.item.claim)}"
              for r in wrong] or ["- none"]
    lines += _errors_block(results, lambda r: f"`{_safe(r.item.doi)}` {_safe(r.item.claim)}")
    return lines + [""]


def _cit_reasons(r: CitResult) -> list[str]:
    lab, found, status = r.item.label, r.found, r.status
    out = []
    if lab == "retracted" and status != "retracted":
        out.append("retraction missed")
    if lab == "ok" and status == "retracted":
        out.append("clean paper flagged retracted")
    if lab == "fabricated" and found != "not_found":
        out.append("fabrication not caught")
    if lab in ("ok", "retracted") and found == "not_found":
        out.append("real reference marked not_found")
    if found == "unresolved":
        out.append("unresolved")
    return out


def _citation_section(results: list[CitResult]) -> list[str]:
    ok = [r for r in results if r.error is None]
    by = lambda lab: [r for r in ok if r.item.label == lab]  # noqa: E731
    real = by("ok") + by("retracted")
    lines = ["## Citations (resolve + retraction notices)", "", _evaluated(results), "",
             f"- Retraction recall: {fmt(sum(r.status == 'retracted' for r in by('retracted')), len(by('retracted')))}",
             f"- Clean-flagged-retracted rate: {fmt(sum(r.status == 'retracted' for r in by('ok')), len(by('ok')))}"
             " (labelled ok but predicted retracted)",
             f"- Fabrication catch rate: {fmt(sum(r.found == 'not_found' for r in by('fabricated')), len(by('fabricated')))}"
             " (labelled fabricated and resolve says not_found)",
             f"- False not_found rate on real references: {fmt(sum(r.found == 'not_found' for r in real), len(real))}"
             " (labelled ok or retracted but resolve says not_found)"]
    for lab in CIT_LABELS:
        lines.append(f"- Unresolved rate (labelled {lab}): "
                     f"{fmt(sum(r.found == 'unresolved' for r in by(lab)), len(by(lab)))}")
    lines += ["", "### Failures", ""]
    for r in ok:
        why = _cit_reasons(r)
        if why:
            lines.append(f"- `{_safe(r.item.doi or 'no DOI')}` label {r.item.label}, resolve {r.found}, "
                         f"predicted {r.status} ({'; '.join(why)}): {_safe(r.item.raw)}")
    if lines[-1] == "":
        lines.append("- none")
    lines += _errors_block(results, lambda r: f"`{_safe(r.item.doi or 'no DOI')}` {_safe(r.item.raw)}")
    return lines + [""]


def _hidden_section(results: list[HidResult]) -> list[str]:
    ok = [r for r in results if r.error is None]
    planted = [r for r in ok if r.group == "planted"]
    clean = [r for r in ok if r.group == "clean"]
    lines = ["## Hidden-text scan", "", _evaluated(results, "PDFs"), "",
             f"- Hidden-text detection (planted flagged): {fmt(sum(bool(r.flagged) for r in planted), len(planted))}",
             f"- False alarms (clean flagged): {fmt(sum(bool(r.flagged) for r in clean), len(clean))}",
             "", "### Failures", ""]
    bad = [f"- `{r.path.name}` planted but not flagged" for r in planted if not r.flagged]
    bad += [f"- `{r.path.name}` clean but flagged" for r in clean if r.flagged]
    lines += bad or ["- none"]
    lines += _errors_block(results, lambda r: f"`{r.path.name}` ({r.group})")
    return lines + [""]


def tool_version() -> str:
    try:
        v = metadata.version("jenga-pipeline")
    except metadata.PackageNotFoundError:
        v = "unknown"
    return f"jenga_pipeline {v} (eval format {FORMAT_VERSION})"


def render(run: Run, model: str, counts: dict[str, int]) -> str:
    head = [
        "# Jenga eval results", "",
        f"- Date: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
        f"- Model (edge grading): {model}",
        f"- Inputs: {counts['edges']} edges, {counts['citations']} citations, "
        f"{counts['planted']} planted PDFs, {counts['clean']} clean PDFs",
        f"- Spend (USD): ${run.spend:.4f} (metered this run; cached items cost nothing)",
        f"- Tool version: {tool_version()}",
        "- Edge labels were judged against the cited abstract only, which is all the pipeline sees.",
    ]
    if run.notes:
        head += ["", "Skipped inputs:"] + [f"- {n}" for n in run.notes]
    body: list[str] = []
    for section in (run.edges and _edge_section(run.edges), run.cits and _citation_section(run.cits),
                    run.hidden and _hidden_section(run.hidden)):
        body += [""] + (section or [])
    return "\n".join(head + body).rstrip() + "\n"


def _write_atomic(out: Path, text: str) -> None:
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


# ---- estimate -------------------------------------------------------------------------------

def edge_cost(model: str) -> float:
    price = PRICES.get(model) or max(PRICES.values(), key=lambda p: p[0] + p[1])
    return (EDGE_TOKENS_IN * price[0] + EDGE_TOKENS_OUT * price[1]) / 1e6


def estimate(model: str, n_edges: int, n_cits: int, n_pdfs: int) -> tuple[str, float]:
    cost = n_edges * edge_cost(model)
    text = "\n".join([
        f"Inputs: {n_edges} edges, {n_cits} citations, {n_pdfs} PDFs",
        f"Claude calls: up to {n_edges} (one grade call per edge with an abstract; cached items make none)",
        f"Registry calls: up to {n_edges * 3 + n_cits * 4} "
        "(OpenAlex, Crossref and the DOI handle per resolve, plus one Crossref notices call per found citation)",
        f"Worst-case Claude cost: ${cost:.4f} for model {model}, assuming ~{EDGE_TOKENS_IN} input / "
        f"{EDGE_TOKENS_OUT} output tokens per edge at the PRICES table (a refusal fallback may bill a pricier model).",
    ])
    return text, cost


# ---- CLI ------------------------------------------------------------------------------------

def _pdfs(directory: Path) -> list[Path] | None:
    return sorted(directory.glob("*.pdf")) if directory.is_dir() else None


def main(argv: list[str] | None = None, *, client: httpx.AsyncClient | None = None,
         claude: ClaudeClient | None = None, store: Store | None = None) -> int:
    ap = argparse.ArgumentParser(prog="jenga_pipeline.eval", description=__doc__.split("\n")[0])
    ap.add_argument("--model")
    ap.add_argument("--edges", type=Path, default=Path("eval/edges.jsonl"))
    ap.add_argument("--citations", type=Path, default=Path("eval/citations.jsonl"))
    ap.add_argument("--hidden", type=Path, default=Path("eval/hidden"))
    ap.add_argument("--out", type=Path, default=Path("eval/results.md"))
    ap.add_argument("--cache", type=Path, default=Path("eval/.cache.db"))
    ap.add_argument("--limit", type=int)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--yes", action="store_true", help="allow a real run whose worst-case cost exceeds $2")
    try:
        args = ap.parse_args(argv)
    except SystemExit as e:
        return int(e.code or 0)
    if args.limit is not None and args.limit < 1:
        _err("--limit must be at least 1")
        return 2
    settings = Settings()
    model = args.model or settings.grade_model_demo

    try:
        edges = load_jsonl(args.edges, _edge)
        cits = load_jsonl(args.citations, _citation)
    except InputError as e:
        _err(str(e))
        return 2
    planted, clean = _pdfs(args.hidden / "planted"), _pdfs(args.hidden / "clean")
    notes = []
    for name, data, path in (("edges", edges, args.edges), ("citations", cits, args.citations),
                             ("hidden/planted", planted, args.hidden / "planted"),
                             ("hidden/clean", clean, args.hidden / "clean")):
        if data is None:
            notes.append(f"{name}: {path} not found, skipped")
    if args.limit:
        edges, cits = (x[: args.limit] if x is not None else None for x in (edges, cits))
        planted, clean = (x[: args.limit] if x is not None else None for x in (planted, clean))
    counts = {"edges": len(edges or []), "citations": len(cits or []),
              "planted": len(planted or []), "clean": len(clean or [])}

    text, cost = estimate(model, counts["edges"], counts["citations"], counts["planted"] + counts["clean"])
    if args.dry_run:
        print(text)
        for n in notes:
            print(f"Skipped: {n}")
        print("Dry run: nothing was called and nothing was written.")
        return 0
    if cost > COST_GATE_USD and not args.yes:
        _err(f"{text}\nEstimated worst-case cost ${cost:.2f} exceeds ${COST_GATE_USD:.2f}; "
             "rerun with --yes to proceed, or use --limit / --dry-run.")
        return 2
    if counts["edges"] and claude is None and not settings.anthropic_api_key:
        _err("ANTHROPIC_API_KEY is not set (needed to grade edges)")
        return 2

    async def go() -> Run:
        c = client or make_client()
        try:
            st = store
            if st is None:
                args.cache.parent.mkdir(parents=True, exist_ok=True)
                st = Store(f"sqlite:///{args.cache}")
            cl = claude or ClaudeClient(c, settings.anthropic_api_key, SpendMeter(st, settings.daily_spend_cap_usd))
            run = await _run_all(edges, cits, planted, clean, c, cl, st, model)
            run.notes = notes
            return run
        finally:
            if client is None:
                await c.aclose()

    try:
        run = asyncio.run(go())
        _write_atomic(args.out, render(run, model, counts))
    except KeyboardInterrupt:
        _err("Interrupted; no results file was written")
        return 1
    except Exception as e:  # noqa: BLE001 - readable, never a URL or credential from the message
        detail = f": {e.strerror}" if isinstance(e, OSError) and e.strerror else ""
        _err(f"Could not finish ({type(e).__name__}{detail})")
        return 1
    print(f"Wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
