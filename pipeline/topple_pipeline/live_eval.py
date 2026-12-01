"""Run sample paragraphs through POST /claims/check and report time, cost and verdicts.

    python -m topple_pipeline.live_eval                      # samples in eval/live/samples.json, local server
    python -m topple_pipeline.live_eval --api https://...    # a deployed server
    python -m topple_pipeline.live_eval --only fake-doi      # one sample
    python -m topple_pipeline.live_eval --save-sample extension/static/sample.json --only ai-tutoring

Each check costs real Claude money on the server (about a few cents; capped at $0.50 a check).
With TOPPLE_KEY (and TOPPLE_PROVIDER, default anthropic) set, the checks use that key instead.

A sample may list expectations: {"substring of a claim": "supported" | "shaky" | "unsupported" |
"unverified"}. The report marks each as met or missed, which makes the samples a small eval.
Exit code: 0 when every check ran, 1 when any failed, 2 for bad usage.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

import httpx

DEFAULT_SAMPLES = Path(__file__).resolve().parents[2] / "eval" / "live" / "samples.json"
DEFAULT_API = "http://localhost:8000"
TIMEOUT_S = 150.0
VERDICTS = ("supported", "shaky", "unsupported", "unverified")


@dataclass
class Outcome:
    id: str
    ok: bool
    seconds: float | None = None
    cost_usd: float | None = None
    claims: list[dict] = field(default_factory=list)
    error: str | None = None
    met: list[tuple[str, str, str | None]] = field(default_factory=list)  # (substring, expected, got)
    response: dict | None = None


def load_samples(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError("samples file must be a JSON list")
    for i, s in enumerate(data):
        if not isinstance(s, dict) or not isinstance(s.get("id"), str) or not isinstance(s.get("text"), str):
            raise ValueError(f"sample {i} needs a string id and text")
        exp = s.get("expect", {})
        if not isinstance(exp, dict) or any(v not in VERDICTS for v in exp.values()):
            raise ValueError(f"sample {s['id']}: expect maps claim substrings to one of {', '.join(VERDICTS)}")
    return data


def _headers() -> dict[str, str]:
    key = os.environ.get("TOPPLE_KEY", "").strip()
    if not key:
        return {}
    return {"X-Topple-Provider": os.environ.get("TOPPLE_PROVIDER", "anthropic"), "X-Topple-Key": key}


def check_expectations(sample: dict, claims: list[dict]) -> list[tuple[str, str, str | None]]:
    out = []
    for needle, want in sample.get("expect", {}).items():
        hit = next((c for c in claims if needle.lower() in c.get("text", "").lower()), None)
        out.append((needle, want, hit["verdict"] if hit else None))
    return out


async def run_one(client: httpx.AsyncClient, sample: dict) -> Outcome:
    try:
        r = await client.post("/claims/check", json={"text": sample["text"]}, headers=_headers(), timeout=TIMEOUT_S)
    except httpx.HTTPError as e:
        return Outcome(sample["id"], False, error=f"couldn't reach the server ({type(e).__name__})")
    try:
        body = r.json()
    except ValueError:
        body = None
    if r.status_code != 200 or not isinstance(body, dict):
        detail = body.get("detail") if isinstance(body, dict) else None
        return Outcome(sample["id"], False, error=f"HTTP {r.status_code}: {detail or r.text[:200]}")
    usage = body.get("usage") or {}
    claims = body.get("claims") or []
    return Outcome(sample["id"], True, usage.get("seconds"), usage.get("cost_usd"), claims,
                   met=check_expectations(sample, claims), response=body)


async def run(client: httpx.AsyncClient, samples: list[dict]) -> list[Outcome]:
    # One at a time: the server allows 3 checks at once and timings are clearer serially.
    return [await run_one(client, s) for s in samples]


def _sources(c: dict) -> str:
    origins = list((c.get("origins") or {}).values())
    named, found = origins.count("named"), origins.count("found")
    bits = [f"{named} cited" if named else "", f"{found} found" if found else ""]
    return ", ".join(b for b in bits if b) or "no sources"


def report(samples: list[dict], outcomes: list[Outcome]) -> str:
    lines: list[str] = []
    for s, o in zip(samples, outcomes):
        head = f"[{o.id}]"
        if not o.ok:
            lines += [f"{head} FAILED: {o.error}", ""]
            continue
        secs = f"{o.seconds:.1f} s" if o.seconds is not None else "? s"
        cost = f"${o.cost_usd:.3f}" if o.cost_usd is not None else "$?"
        lines.append(f"{head} {secs}  {cost}  {len(o.claims)} claim(s)" + (f"  ({s['note']})" if s.get("note") else ""))
        for c in o.claims:
            text = c.get("text", "")
            text = text if len(text) <= 90 else text[:87] + "..."
            lines.append(f"  {c.get('verdict', '?'):<11} {text}")
            extra = _sources(c) + (f'; searched "{c["query"]}"' if c.get("query") else "")
            lines.append(f"  {'':<11} {extra}")
            nums = c.get("numbers") or {}
            if nums.get("status") == "unconfirmed":
                missing = [f["text"] for f in nums.get("figures", []) if not f.get("found_in")]
                lines.append(f"  {'':<11} FIGURE NOT FOUND in any backing abstract: {', '.join(missing)}")
            elif nums.get("status") == "confirmed":
                lines.append(f"  {'':<11} figures confirmed: {', '.join(f['text'] for f in nums.get('figures', []))}")
        for needle, want, got in o.met:
            mark = "ok  " if got == want else "MISS"
            lines.append(f"  {mark} expected {want} for \"{needle}\", got {got or 'no matching claim'}")
        lines.append("")
    done = [o for o in outcomes if o.ok]
    checks = [m for o in done for m in o.met]
    secs = [o.seconds for o in done if o.seconds is not None]
    cost = sum(o.cost_usd or 0 for o in done)
    summary = f"{len(done)}/{len(outcomes)} checks ran"
    if secs:
        summary += f", {sum(secs) / len(secs):.1f} s average, {max(secs):.1f} s slowest"
    summary += f", ${cost:.3f} total"
    if checks:
        summary += f", expectations met {sum(1 for _, w, g in checks if w == g)}/{len(checks)}"
    lines.append(summary)
    return "\n".join(lines)


def save_sample(path: Path, sample: dict, outcome: Outcome) -> None:
    """Write a real result for the extension's demo mode (extension/static/sample.json)."""
    assert outcome.response is not None
    data = {"text": sample["text"], "result": {"claims": outcome.response["claims"]},
            "illustrative": False, "note": f"Real check of sample '{sample['id']}'"}
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m topple_pipeline.live_eval", description=__doc__.split("\n\n")[0])
    p.add_argument("--api", default=os.environ.get("TOPPLE_API_URL", DEFAULT_API), help=f"server address (default {DEFAULT_API})")
    p.add_argument("--samples", type=Path, default=DEFAULT_SAMPLES, help="samples JSON file")
    p.add_argument("--only", action="append", default=[], metavar="ID", help="run just this sample (repeatable)")
    p.add_argument("--json", type=Path, metavar="FILE", help="also write the raw results here")
    p.add_argument("--save-sample", type=Path, metavar="FILE",
                   help="write the first sample's real result for the extension's demo mode")
    args = p.parse_args(argv)
    try:
        samples = load_samples(args.samples)
    except (OSError, ValueError) as e:
        print(f"Can't read the samples: {e}", file=sys.stderr)
        return 2
    if args.only:
        samples = [s for s in samples if s["id"] in args.only]
        if not samples:
            print(f"No sample with id {', '.join(args.only)}", file=sys.stderr)
            return 2

    async def go() -> list[Outcome]:
        async with httpx.AsyncClient(base_url=args.api.rstrip("/")) as client:
            return await run(client, samples)

    print(f"Checking {len(samples)} sample(s) against {args.api} ...\n", file=sys.stderr)
    outcomes = asyncio.run(go())
    print(report(samples, outcomes))
    if args.json:
        args.json.write_text(json.dumps([o.__dict__ for o in outcomes], indent=2, default=str) + "\n", encoding="utf-8")
    if args.save_sample:
        if outcomes[0].ok:
            save_sample(args.save_sample, samples[0], outcomes[0])
            print(f"\nSaved the result of '{samples[0]['id']}' to {args.save_sample}; rebuild the extension to use it.", file=sys.stderr)
        else:
            print("\nNot saved: that check failed.", file=sys.stderr)
    return 0 if all(o.ok for o in outcomes) else 1


if __name__ == "__main__":
    sys.exit(main())
