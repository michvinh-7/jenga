"""Accuracy eval: runs the real resolve / notices / grade / hidden-text code on hand-labelled sets.

    python -m topple_pipeline.eval [--model M] [--edges eval/edges.jsonl] [--citations eval/citations.jsonl]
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

from topple_pipeline.claude import PRICES, ClaudeClient, SpendMeter
from topple_pipeline.config import Settings
from topple_pipeline.extract import RefInput
from topple_pipeline.grade import grade_edge
from topple_pipeline.hidden import scan_hidden_text
from topple_pipeline.http import make_client
from topple_pipeline.notices import check_notices, citation_node
from topple_pipeline.parse import parse_pdf
from topple_pipeline.resolve import add_abstracts, normalise_doi, resolve_reference
from topple_pipeline.store import Store

FORMAT_VERSION = 1
VERDICTS = ["supported", "partly", "contradicted", "cant_verify"]
CIT_LABELS = ["retracted", "ok", "fabricated"]
EDGE_TOKENS_IN, EDGE_TOKENS_OUT = 1500, 300  # typical per-edge usage for the estimate
UPPER_TOKENS_IN, UPPER_TOKENS_OUT = 2500, 2000  # system + tool + 2000-char claim + 6000-char abstract; grade max_tokens
UPPER_ATTEMPTS = 2  # a refusal fallback bills the declined attempt too
COST_GATE_USD = 2.0
CONCURRENCY = 1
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


def load_jsonl(path: Path, build: Callable[[dict], object], key: Callable[[object], object]) -> list | None:
    """Rows of a JSONL file, or None when the file does not exist. Errors name file:line;
    a repeated item (same `key`) is an error naming the line of the second occurrence."""
    if not path.is_file():
        return None
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        raise InputError(f"Could not read {path}") from None
    items = []
    seen: set = set()
    for n, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError("each line must be a JSON object")
            item = build(row)
        except (ValueError, TypeError) as e:
            raise InputError(f"{path}:{n}: {_safe(e)}") from None
        k = key(item)
        if k in seen:
            raise InputError(f"{path}:{n}: duplicate item (same DOI/reference already on an earlier line)")
        seen.add(k)
        items.append(item)
    return items


def _doi_key(doi: str | None) -> str | None:
    return (normalise_doi(doi) or doi.strip()).lower() if doi else None


def _edge_key(e: EdgeItem) -> tuple:
    return (_doi_key(e.doi), e.claim)


def _cit_key(c: CitItem) -> str:
    return _doi_key(c.doi) or c.raw


# ---- results --------------------------------------------------------------------------------

@dataclass
class EdgeResult:
    item: EdgeItem
    predicted: str | None = None
    error: str | None = None  # only an unexpected exception escaping the item
    unavailable: bool = False  # grading failed; scored as production shows it (cant_verify)
    unresolved: bool = False  # the DOI could not be resolved; scored as production shows it

    @property
    def outage(self) -> bool:
        return self.unavailable or self.unresolved

    @property
    def cause(self) -> str:
        return " + ".join(c for c, on in (("grading unavailable", self.unavailable),
                                          ("DOI not resolvable", self.unresolved)) if on)


@dataclass
class CitResult:
    item: CitItem
    found: str | None = None
    status: str | None = None
    error: str | None = None  # only an unexpected exception escaping the item
    notice_unavailable: bool = False  # found, notice check incomplete, shown as ok
    unresolved_doi: bool = False  # a DOI-bearing item the registries could not settle

    @property
    def outage(self) -> bool:
        return self.notice_unavailable or self.unresolved_doi

    @property
    def cause(self) -> str:
        return " + ".join(c for c, on in (("notice check unavailable", self.notice_unavailable),
                                          ("registry unresolved", self.unresolved_doi)) if on)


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
        await add_abstracts(client, [resolved])
        g = await grade_edge(claude, store, model, item.claim, resolved)
        return EdgeResult(item, predicted=g.verdict, unavailable=g.unavailable,
                          unresolved=resolved.found == "unresolved")
    except Exception as e:  # noqa: BLE001 - one bad item never sinks the run
        return EdgeResult(item, error=f"{type(e).__name__}")


async def _one_cit(i: int, item: CitItem, client, store) -> CitResult:
    await asyncio.sleep(1.5)  # stay under Crossref's rate limit
    try:
        resolved = await resolve_reference(client, store, _ref(i, item))
        notice = None
        if resolved.found == "found" and (resolved.doi or resolved.openalex_is_retracted):
            notice = await check_notices(client, store, resolved.doi or "", resolved.openalex_is_retracted)
        status = citation_node(resolved, notice).status
        gap = notice is not None and not notice.checked and status == "ok"
        return CitResult(item, found=resolved.found, status=status, notice_unavailable=gap,
                         unresolved_doi=resolved.found == "unresolved" and bool(item.doi))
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


class _SumMeter:
    """Wraps the real meter and adds up what this run records (safe across UTC midnight)."""

    def __init__(self, inner):
        self.inner = inner
        self.total = 0.0

    def record(self, model: str, input_tokens: int, output_tokens: int) -> float:
        cost = self.inner.record(model, input_tokens, output_tokens)
        self.total += cost
        return cost

    def __getattr__(self, name: str):
        return getattr(self.inner, name)


async def _run_all(edges, cits, planted, clean, client, claude, store, model) -> Run:
    run = Run()
    meter = _SumMeter(claude.meter) if claude else None
    if claude:
        claude.meter = meter
    try:
        if edges is not None:
            run.edges = await _bounded([_one_edge(i, e, client, claude, store, model) for i, e in enumerate(edges)])
        if cits is not None:
            run.cits = await _bounded([_one_cit(i, c, client, store) for i, c in enumerate(cits)])
        if planted is not None or clean is not None:
            run.hidden = [_scan(p, "planted") for p in planted or []] + [_scan(p, "clean") for p in clean or []]
    finally:
        if claude and meter:
            claude.meter = meter.inner
    run.spend = meter.total if meter else 0.0
    return run


# ---- report ---------------------------------------------------------------------------------

def rate(num: int, den: int, err: int = 0, failure: bool = False, outage: int = 0, outage_hit: int = 0) -> str:
    """`num/den = pct`, plus a strict (worst-case) figure when anything in the population errored or
    depended on an outage. `outage` = outage-dependent items in the population, `outage_hit` = those of
    them that count in `num`. Strict treats errors and outage items as the worst case: a success rate
    drops the outage items that happened to be hits and adds errors to the denominator; a failure rate
    counts every outage item that is not already a failure, and every error, as a failure."""
    base = fmt(num, den)
    if not err and not outage:
        return base
    alt = fmt(num + (outage - outage_hit) + err, den + err) if failure else fmt(num - outage_hit, den + err)
    return f"{base} (strict: {alt})"


def _outage_block(rows: list, line: Callable) -> list[str]:
    out = ["", "### Outage-dependent items", "",
           "Items whose result depended on a registry or Claude outage, listed whether or not they matched "
           "their label. The strict figures treat them as the worst case (lower success rates, higher failure rates); rerun until none remain (unavailable "
           "results are not cached), or report them.", "", f"Count: {len(rows)}", ""]
    return out + ([line(r) for r in rows] or ["- none"])


def _evaluated(results: list, noun: str = "items") -> str:
    bad = sum(r.error is not None for r in results)
    return f"{len(results)} {noun}: {len(results) - bad} evaluated, {bad} errored"


def _errors_block(results: list, describe: Callable) -> list[str]:
    errs = [r for r in results if r.error]
    if not errs:
        return []
    return ["", "### Errors (unexpected failures; counted as misses in the strict figures)", ""] + [
        f"- {describe(r)}: {_safe(r.error, 200)}" for r in errs]


def _edge_section(results: list[EdgeResult]) -> list[str]:
    ok = [r for r in results if r.error is None]
    errs = [r for r in results if r.error is not None]
    correct = sum(r.predicted == r.item.label for r in ok)
    non_sup = [r for r in ok if r.item.label != "supported"]
    err_non_sup = sum(r.item.label != "supported" for r in errs)
    false_sup = sum(r.predicted == "supported" for r in non_sup)
    out_ok = [r for r in ok if r.outage]
    out_non_sup = [r for r in out_ok if r.item.label != "supported"]
    lines = ["## Edges (claim to cited abstract)", "", _evaluated(results), "",
             f"- Edge accuracy: {rate(correct, len(ok), len(errs), False, len(out_ok), sum(r.predicted == r.item.label for r in out_ok))}",
             f"- False-Supported rate: "
             f"{rate(false_sup, len(non_sup), err_non_sup, True, len(out_non_sup), sum(r.predicted == 'supported' for r in out_non_sup))}"
             " (labelled not supported but graded supported / all labelled not supported)",
             f"- Of the scored edges, grading unavailable: {sum(r.unavailable for r in ok)}; "
             f"DOI not resolvable: {sum(r.unresolved for r in ok)} "
             "(scored as cant_verify, which is what a user would see; grading failures are not cached, "
             "so a rerun retries them)",
             "", "### Confusion matrix (rows = label, columns = predicted)", "",
             "| label \\ predicted | " + " | ".join(VERDICTS) + " |", "|---|" + "---|" * len(VERDICTS)]
    for lab in VERDICTS:
        cells = [str(sum(r.item.label == lab and r.predicted == p for r in ok)) for p in VERDICTS]
        lines.append(f"| {lab} | " + " | ".join(cells) + " |")
    lines += ["", "### Failures", ""]
    for r in ok:
        if r.predicted == r.item.label:
            continue
        note = ""
        if r.unavailable:
            note = " [grading unavailable: refusal, outage or malformed answer]"
        elif r.unresolved:
            note = " [DOI not resolvable, e.g. DataCite]"
        lines.append(f"- `{_safe(r.item.doi)}` label {r.item.label}, predicted {r.predicted}{note}: "
                     f"{_safe(r.item.claim)}")
    if lines[-1] == "":
        lines.append("- none")
    lines += _outage_block(out_ok, lambda r: (
        f"- `{_safe(r.item.doi)}` label {r.item.label}, predicted {r.predicted}, cause: {r.cause}: "
        f"{_safe(r.item.claim)}"))
    lines += _errors_block(results, lambda r: f"`{_safe(r.item.doi)}` {_safe(r.item.claim)}")
    return lines + [""]


def _cit_reasons(r: CitResult) -> list[str]:
    lab, found, status = r.item.label, r.found, r.status
    out = []
    if lab == "retracted" and status != "retracted":
        out.append("retraction missed")
    if lab == "ok" and status == "retracted":
        out.append("clean paper flagged retracted")
    if lab == "ok" and status in ("concern", "corrected"):
        out.append(f"clean paper flagged {status}")
    if lab == "fabricated" and found != "not_found":
        out.append("fabrication not caught")
    if lab in ("ok", "retracted") and found == "not_found":
        out.append("real reference marked not_found")
    if found == "unresolved":
        out.append("unresolved")
    if out and r.notice_unavailable:
        out.append("notice check unavailable")
    return out


def _citation_section(results: list[CitResult]) -> list[str]:
    ok = [r for r in results if r.error is None]
    errs = [r for r in results if r.error is not None]
    by = lambda lab: [r for r in ok if r.item.label == lab]  # noqa: E731
    err_of = lambda *labs: sum(r.item.label in labs for r in errs)  # noqa: E731
    real = by("ok") + by("retracted")
    n = lambda rows, pred: sum(pred(r) for r in rows)  # noqa: E731

    def m(rows, pred, errors, failure, outage_of=lambda r: r.outage):
        outs = [r for r in rows if outage_of(r)]
        return rate(n(rows, pred), len(rows), errors, failure, len(outs), n(outs, pred))

    retracted = lambda r: r.status == "retracted"  # noqa: E731
    flagged = lambda r: r.status in ("corrected", "concern")  # noqa: E731
    caught = lambda r: r.found == "not_found"  # noqa: E731
    lines = ["## Citations (resolve + retraction notices)", "", _evaluated(results), "",
             f"- Retraction recall: {m(by('retracted'), retracted, err_of('retracted'), False)}",
             f"- Clean-flagged-retracted rate: {m(by('ok'), retracted, err_of('ok'), True)}"
             " (labelled ok but predicted retracted)",
             f"- Clean flagged corrected/concern: {m(by('ok'), flagged, err_of('ok'), True)}"
             " (labelled ok but predicted corrected or concern)",
             f"- Fabrication catch rate: {m(by('fabricated'), caught, err_of('fabricated'), False)}"
             " (labelled fabricated and resolve says not_found)",
             f"- False not_found rate on real references: {m(real, caught, err_of('ok', 'retracted'), True, lambda r: r.unresolved_doi)}"
             " (labelled ok or retracted but resolve says not_found)"]
    for lab in CIT_LABELS:
        lines.append(f"- Unresolved rate (labelled {lab}): "
                     f"{m(by(lab), lambda r: r.found == 'unresolved', err_of(lab), True, lambda r: r.unresolved_doi)}")
    lines.append(f"- Notice check unavailable: {sum(r.notice_unavailable for r in ok)} "
                 "(scored as shown to users, i.e. ok; these are not cached, so rerun to retry)")
    lines += ["", "### Failures", ""]
    for r in ok:
        why = _cit_reasons(r)
        if why:
            lines.append(f"- `{_safe(r.item.doi or 'no DOI')}` label {r.item.label}, resolve {r.found}, "
                         f"predicted {r.status} ({'; '.join(why)}): {_safe(r.item.raw)}")
    if lines[-1] == "":
        lines.append("- none")
    lines += _outage_block([r for r in ok if r.outage], lambda r: (
        f"- `{_safe(r.item.doi or 'no DOI')}` label {r.item.label}, resolve {r.found}, predicted {r.status}, "
        f"cause: {r.cause}: {_safe(r.item.raw)}"))
    lines += _errors_block(results, lambda r: f"`{_safe(r.item.doi or 'no DOI')}` {_safe(r.item.raw)}")
    return lines + [""]


def _hidden_section(results: list[HidResult]) -> list[str]:
    ok = [r for r in results if r.error is None]
    errs = [r for r in results if r.error is not None]
    planted = [r for r in ok if r.group == "planted"]
    clean = [r for r in ok if r.group == "clean"]
    e_pl, e_cl = sum(r.group == "planted" for r in errs), sum(r.group == "clean" for r in errs)
    lines = ["## Hidden-text scan", "", _evaluated(results, "PDFs"), "",
             "- Hidden-text detection (planted flagged): "
             f"{rate(sum(bool(r.flagged) for r in planted), len(planted), e_pl)}",
             f"- False alarms (clean flagged): {rate(sum(bool(r.flagged) for r in clean), len(clean), e_cl, True)}",
             "", "### Failures", ""]
    bad = [f"- `{r.path.name}` planted but not flagged" for r in planted if not r.flagged]
    bad += [f"- `{r.path.name}` clean but flagged" for r in clean if r.flagged]
    lines += bad or ["- none"]
    lines += _errors_block(results, lambda r: f"`{r.path.name}` ({r.group})")
    return lines + [""]


def tool_version() -> str:
    try:
        v = metadata.version("topple-pipeline")
    except metadata.PackageNotFoundError:
        v = "unknown"
    return f"topple_pipeline {v} (eval format {FORMAT_VERSION})"


def render(run: Run, model: str, counts: dict[str, int]) -> str:
    head = [
        "# Topple eval results", "",
        f"- Date: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
        f"- Model (edge grading): {model}",
        f"- Inputs: {counts['edges']} edges, {counts['citations']} citations, "
        f"{counts['planted']} planted PDFs, {counts['clean']} clean PDFs",
        f"- Spend (USD): ${run.spend:.4f} (metered this run; cached items cost nothing)",
        f"- Tool version: {tool_version()}",
        "- Edge labels were judged against the cited abstract only, which is all the pipeline sees.",
        "- Items are scored as a user would see them, outage-dependent ones included; only unexpected crashes are "
        "'errors', and a headline figure shows a 'strict' value (errors and outage-dependent items as misses) beside it when there are any.",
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
        os.chmod(tmp, 0o644)
        os.replace(tmp, out)
    except BaseException:
        with suppress(OSError):
            os.unlink(tmp)
        raise


# ---- estimate -------------------------------------------------------------------------------

def edge_cost(model: str) -> float:
    price = PRICES.get(model) or max(PRICES.values(), key=lambda p: p[0] + p[1])
    return (EDGE_TOKENS_IN * price[0] + EDGE_TOKENS_OUT * price[1]) / 1e6


def upper_cost() -> float:
    price = max(PRICES.values(), key=lambda p: p[0] + p[1])
    return UPPER_ATTEMPTS * (UPPER_TOKENS_IN * price[0] + UPPER_TOKENS_OUT * price[1]) / 1e6


def estimate(model: str, n_edges: int, n_cits: int, n_pdfs: int) -> tuple[str, float]:
    typical, upper = n_edges * edge_cost(model), n_edges * upper_cost()
    text = "\n".join([
        f"Inputs: {n_edges} edges, {n_cits} citations, {n_pdfs} PDFs",
        f"Claude calls: up to {n_edges} (one grade call per edge with an abstract; cached items make none)",
        f"Registry calls: up to {2 * (n_edges * 3 + n_cits * 4)} (OpenAlex, Crossref and the DOI handle per resolve, "
        "plus one Crossref notices call per found citation; up to 2x with the one retry)",
        f"Typical estimate: ${typical:.4f} for model {model}, assuming ~{EDGE_TOKENS_IN} input / "
        f"{EDGE_TOKENS_OUT} output tokens per edge",
        f"Upper bound: ${upper:.4f}, assuming up to {UPPER_ATTEMPTS} billed attempts per edge (a refusal fallback "
        f"bills the declined attempt too), each ~{UPPER_TOKENS_IN} input tokens (system + tool + 2000-char claim + "
        f"6000-char abstract) and {UPPER_TOKENS_OUT} output tokens (the call's max_tokens), priced at the "
        "most expensive PRICES entry because a fallback may bill a pricier model",
    ])
    return text, upper


# ---- CLI ------------------------------------------------------------------------------------

def _pdfs(directory: Path) -> list[Path] | None:
    return sorted(directory.glob("*.pdf")) if directory.is_dir() else None


EVAL_HELP = """\
Measure how accurate the checks are, using examples you labelled by hand.

It runs the real lookup, retraction-check and grading code on your examples and
writes a report of what it got right and wrong. Put your labelled files in eval/
(templates: eval/*.example.jsonl; format: eval/README.md).
"""

EVAL_EXAMPLES = """\
examples:
  topple eval --dry-run        see what would run and the most it could cost; spends nothing
  topple eval --limit 10       a cheap trial on the first 10 items per file
  topple eval                  the full run; writes eval/results.md
  topple eval --yes            allow a full run that could cost more than $2

Start with --dry-run. The report shows each rate twice: as measured, and "strict",
which counts errors and outages as misses so the numbers cannot flatter you.
Exit codes: 0 ok, 1 unexpected failure, 2 bad usage, bad input, missing key or cost gate.
"""


def main(argv: list[str] | None = None, *, client: httpx.AsyncClient | None = None,
         claude: ClaudeClient | None = None, store: Store | None = None,
         prog: str = "topple_pipeline.eval") -> int:
    ap = argparse.ArgumentParser(prog=prog, description=EVAL_HELP, epilog=EVAL_EXAMPLES,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", help="Claude model used for grading (default: the public grading model)")
    ap.add_argument("--edges", type=Path, default=Path("eval/edges.jsonl"), help="labelled claim-to-source examples (default: %(default)s)")
    ap.add_argument("--citations", type=Path, default=Path("eval/citations.jsonl"), help="labelled reference examples (default: %(default)s)")
    ap.add_argument("--hidden", type=Path, default=Path("eval/hidden"), help="folder of PDFs for the hidden-text check (default: %(default)s)")
    ap.add_argument("--out", type=Path, default=Path("eval/results.md"), help="where to write the report (default: %(default)s)")
    ap.add_argument("--cache", type=Path, default=Path("eval/.cache.db"), help="cache file, so reruns do not repeat paid work (default: %(default)s)")
    ap.add_argument("--limit", type=int, help="first N items per file or folder")
    ap.add_argument("--dry-run", action="store_true", help="show the plan and the maximum cost, then stop; spends nothing")
    ap.add_argument("--yes", action="store_true", help="allow a real run whose upper-bound cost exceeds $2")
    try:
        args = ap.parse_args(argv)
    except SystemExit as e:
        return int(e.code or 0)
    if args.limit is not None and args.limit < 1:
        _err("--limit must be at least 1")
        return 2
    inputs = (args.edges, args.citations, args.cache)
    same = args.out.exists() and any(p.exists() and os.path.samefile(p, args.out) for p in inputs)
    if args.out.suffix.lower() in (".jsonl", ".pdf") or args.out.resolve() in {p.resolve() for p in inputs} or same:
        _err(f"--out {args.out} would overwrite an input; choose a .md path")
        return 2
    settings = Settings()
    model = args.model or settings.grade_model_demo

    try:
        edges = load_jsonl(args.edges, _edge, _edge_key)
        cits = load_jsonl(args.citations, _citation, _cit_key)
    except InputError as e:
        _err(str(e))
        return 2
    planted, clean = _pdfs(args.hidden / "planted"), _pdfs(args.hidden / "clean")
    notes = []
    sets = {"edges": (edges, args.edges), "citations": (cits, args.citations),
            "hidden/planted": (planted, args.hidden / "planted"), "hidden/clean": (clean, args.hidden / "clean")}
    for name, (data, path) in sets.items():
        if data is None:
            notes.append(f"{name}: {path} not found, skipped")
        elif not data:
            notes.append(f"{name}: {path} is empty, skipped")
    edges, cits, planted, clean = ((x or None) for x in (edges, cits, planted, clean))
    if args.limit:
        edges, cits, planted, clean = (x[: args.limit] if x is not None else None
                                       for x in (edges, cits, planted, clean))
    counts = {"edges": len(edges or []), "citations": len(cits or []),
              "planted": len(planted or []), "clean": len(clean or [])}

    text, upper = estimate(model, counts["edges"], counts["citations"], counts["planted"] + counts["clean"])
    if args.dry_run:
        print(text)
        for n in notes:
            print(f"Skipped: {n}")
        print("Dry run: nothing was called and nothing was written.")
        return 0
    if upper > COST_GATE_USD and not args.yes:
        _err(f"{text}\nUpper-bound cost ${upper:.2f} exceeds ${COST_GATE_USD:.2f}; "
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
