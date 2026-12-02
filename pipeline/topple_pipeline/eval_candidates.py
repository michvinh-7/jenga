"""Draft the citation eval sets for hand review.

    python -m topple_pipeline.eval_candidates [--retracted 25] [--out eval]

Writes <out>/citations.candidates.jsonl (same format as citations.jsonl) and <out>/candidates.review.md
(one row per candidate with the link to open when you spot-check it). Nothing here is ground truth until
you have looked at it: copy the rows you confirmed into citations.jsonl.

- retracted: Crossref retraction notices (Retraction Watch data), original papers fetched and kept if they
  have a title, journal and year; at most 3 per year.
- ok: one never-retracted, never-corrected paper from the same journal and year as each retracted one,
  plus a few arXiv DOIs (DataCite), which a naive checker wrongly calls fake.
- fabricated: invented references; each is dropped unless OpenAlex, Crossref and doi.org all fail to find it.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import sys
from pathlib import Path

import httpx

from topple_pipeline.http import UpstreamError, get_json, make_client, polite_params
from topple_pipeline.resolve import _similar

CROSSREF = "https://api.crossref.org/works"
OPENALEX = "https://api.openalex.org/works"
HANDLE = "https://doi.org/api/handles/"
PER_YEAR = 25
PACE = 0.6  # seconds between calls: Crossref's public pool rate-limits bursts
BACKOFF = 8.0  # seconds to wait after a rate-limited call before trying again
ROUNDS = 4  # get_json already retries once inside each round

ARXIV = [  # real arXiv DOIs (DataCite); confirmed against doi.org at run time
    ("Vaswani A et al. Attention is all you need. arXiv 2017.", "10.48550/arXiv.1706.03762",
     "Attention is all you need", 2017),
    ("Devlin J et al. BERT: pre-training of deep bidirectional transformers for language understanding. arXiv 2018.",
     "10.48550/arXiv.1810.04805", "BERT: pre-training of deep bidirectional transformers for language understanding", 2018),
    ("Kingma DP, Ba J. Adam: a method for stochastic optimization. arXiv 2014.", "10.48550/arXiv.1412.6980",
     "Adam: a method for stochastic optimization", 2014),
    ("He K et al. Deep residual learning for image recognition. arXiv 2015.", "10.48550/arXiv.1512.03385",
     "Deep residual learning for image recognition", 2015),
]

# Invented on purpose: real journal names and years, made-up titles and DOIs. Checked before use.
FABRICATED = [
    ("Haldane M, Orsini T. Longitudinal effects of intermittent fasting on hippocampal volume in older adults. Neurobiol Aging 2019.",
     "10.1016/j.neurobiolaging.2019.11.0993", "Longitudinal effects of intermittent fasting on hippocampal volume in older adults", 2019, "Neurobiology of Aging"),
    ("Brandt K, Oyelaran F. Microplastic burden and gut barrier permeability in urban cohorts. Environ Int 2020.",
     "10.1016/j.envint.2020.108377x", "Microplastic burden and gut barrier permeability in urban cohorts", 2020, "Environment International"),
    ("Castellanos R, Wei L. Sparse retrieval gates improve factual recall in compact language models. J Mach Learn Res 2021.",
     "10.5555/jmlr.2021.88213", "Sparse retrieval gates improve factual recall in compact language models", 2021, "Journal of Machine Learning Research"),
    ("Petrova N, Adeyemi B. Wearable-derived sleep regularity and glycaemic variability in prediabetes. Diabetes Care 2018.",
     "10.2337/dc18-9921x", "Wearable-derived sleep regularity and glycaemic variability in prediabetes", 2018, "Diabetes Care"),
    ("Lindqvist E, Moreau J. Tidal marsh carbon accrual under accelerated sea-level rise. Nat Clim Change 2022.",
     "10.1038/s41558-022-0187x", "Tidal marsh carbon accrual under accelerated sea-level rise", 2022, "Nature Climate Change"),
    ("Okafor C, Brennan D. Peer tutoring dosage and reading gains in early primary schooling. Rev Educ Res 2017.",
     None, "Peer tutoring dosage and reading gains in early primary schooling", 2017, "Review of Educational Research"),
    ("Varga S, Imani P. Cold-chain interruptions and potency loss in routine paediatric vaccines. Vaccine 2020.",
     None, "Cold-chain interruptions and potency loss in routine paediatric vaccines", 2020, "Vaccine"),
    ("Nakamura H, Duarte L. Graph-attention surrogates for protein loop conformation sampling. Bioinformatics 2021.",
     None, "Graph-attention surrogates for protein loop conformation sampling", 2021, "Bioinformatics"),
    ("Abdi Y, Kowalski M. Remote work intensity and team knowledge spillovers in software firms. Res Policy 2019.",
     None, "Remote work intensity and team knowledge spillovers in software firms", 2019, "Research Policy"),
    ("Soren P, Mbeki T. Acoustic monitoring of juvenile cod recruitment in the Barents Sea. Fish Fish 2016.",
     None, "Acoustic monitoring of juvenile cod recruitment in the Barents Sea", 2016, "Fish and Fisheries"),
]


async def _get(client: httpx.AsyncClient, url: str, params: dict | None = None, **kw) -> dict | None:
    """get_json with pacing and a few patient retries. None means 404; UpstreamError means it never answered."""
    for attempt in range(ROUNDS):
        await asyncio.sleep(PACE)
        try:
            return await get_json(client, url, params, **kw)
        except UpstreamError:
            if attempt == ROUNDS - 1:
                raise
            print(f"  rate limited or unavailable ({httpx.URL(url).host}); waiting {BACKOFF * (attempt + 1):.0f}s",
                  file=sys.stderr)
            await asyncio.sleep(BACKOFF * (attempt + 1))
    raise UpstreamError("unreachable")


def work_row(m: dict) -> dict | None:
    """A citations.jsonl row from a Crossref work, or None if it lacks what the eval needs."""
    titles, venues = m.get("title"), m.get("container-title")
    title = titles[0] if isinstance(titles, list) and titles else None
    venue = venues[0] if isinstance(venues, list) and venues else None
    try:
        year = m["issued"]["date-parts"][0][0]
    except (KeyError, IndexError, TypeError):
        year = None
    doi = m.get("DOI")
    if not (isinstance(title, str) and len(title.split()) >= 4 and isinstance(venue, str)
            and isinstance(year, int) and isinstance(doi, str) and m.get("type") == "journal-article"):
        return None
    a0 = (m.get("author") or [{}])[0]
    who = f'{a0.get("family", "Anon")} {(a0.get("given") or "")[:1]}'.strip()
    issn = (m.get("ISSN") or [None])[0]
    return {"raw": f"{who}. {title}. {venue} {year}.", "doi": doi.lower(), "title": title, "year": year,
            "venue": venue, "kind": "journal_article", "_issn": issn}


async def retracted_candidates(client: httpx.AsyncClient, n: int) -> list[dict]:
    dois: list[str] = []
    for _ in range(4):  # each sample is random, so repeat until there are enough distinct DOIs
        try:
            data = await _get(client, CROSSREF, polite_params({
                "filter": "update-type:retraction,from-pub-date:2008-01-01", "sample": 100, "select": "DOI,update-to"}))
        except UpstreamError:
            continue
        items = ((data or {}).get("message") or {}).get("items") or []
        for it in items:
            for u in it.get("update-to") or []:
                d = u.get("DOI")
                if isinstance(d, str) and str(u.get("type", "")).lower() == "retraction" and d.lower() not in dois:
                    dois.append(d.lower())
        if len(dois) >= n * 4:
            break
    if not dois:
        raise SystemExit("Crossref returned no retraction notices (rate limited?). Set CONTACT_EMAIL and rerun in a minute.")
    random.shuffle(dois)
    rows: list[dict] = []
    per_year: dict[int, int] = {}
    for d in dois:
        if len(rows) >= n:
            break
        try:
            data = await _get(client, f"{CROSSREF}/{d}", polite_params())
        except UpstreamError:
            continue
        row = work_row((data or {}).get("message") or {})
        if row and per_year.get(row["year"], 0) < PER_YEAR:
            per_year[row["year"]] = per_year.get(row["year"], 0) + 1
            rows.append({**row, "label": "retracted"})
    return rows


async def has_notice(client: httpx.AsyncClient, doi: str) -> bool:
    data = await _get(client, CROSSREF, polite_params({"filter": f"updates:{doi}", "rows": 1}))
    return bool(((data or {}).get("message") or {}).get("items"))


async def control_for(client: httpx.AsyncClient, row: dict) -> dict | None:
    """A same-journal, same-year paper with no retraction, correction or concern notice."""
    if not row.get("_issn"):
        return None
    y = row["year"]
    try:
        data = await _get(client, CROSSREF, polite_params({
            "filter": f"issn:{row['_issn']},type:journal-article,from-pub-date:{y}-01-01,until-pub-date:{y}-12-31",
            "sample": 8, "select": "DOI,title,author,container-title,issued,type,ISSN,update-to"}))
        for m in ((data or {}).get("message") or {}).get("items") or []:
            cand = work_row(m)
            if cand and cand["doi"] != row["doi"] and not m.get("update-to") and not await has_notice(client, cand["doi"]):
                return {**cand, "label": "ok"}
    except UpstreamError:
        return None  # skip this paper; the others still get a control
    return None


async def arxiv_controls(client: httpx.AsyncClient) -> list[dict]:
    rows = []
    for raw, doi, title, year in ARXIV:
        try:
            h = await _get(client, HANDLE + doi, json_404=True)
        except UpstreamError:
            continue
        if h and h.get("responseCode") == 1:
            rows.append({"raw": raw, "doi": doi.lower(), "title": title, "year": year, "venue": "arXiv",
                         "kind": "preprint", "label": "ok"})
    return rows


async def really_absent(client: httpx.AsyncClient, doi: str | None, title: str) -> bool:
    """True only if no registry knows this reference: DOI (when given) and title both come up empty."""
    try:
        if doi:
            if (await _get(client, f"{CROSSREF}/{doi}", polite_params())) is not None:
                return False
            if (await _get(client, f"{OPENALEX}/doi:{doi}", polite_params())) is not None:
                return False
            h = await _get(client, HANDLE + doi, json_404=True)
            if h is not None and h.get("responseCode") == 1:
                return False
        oa = await _get(client, OPENALEX, polite_params({"search": title, "per_page": 5}))
        for w in (oa or {}).get("results") or []:
            if isinstance(w.get("title"), str) and _similar(title, w["title"]) >= 0.9:
                return False
        cr = await _get(client, CROSSREF, polite_params({"query.bibliographic": title, "rows": 3}))
        for m in ((cr or {}).get("message") or {}).get("items") or []:
            t = (m.get("title") or [""])[0]
            if isinstance(t, str) and _similar(title, t) >= 0.9:
                return False
    except UpstreamError:
        return False  # when a registry cannot answer, do not claim the reference is fabricated
    return True


async def fabricated_candidates(client: httpx.AsyncClient) -> tuple[list[dict], list[str]]:
    rows, dropped = [], []
    for raw, doi, title, year, venue in FABRICATED:
        if await really_absent(client, doi, title):
            row = {"raw": raw, "doi": doi, "title": title, "year": year, "venue": venue,
                   "kind": "journal_article", "label": "fabricated"}
            rows.append(row)
        else:
            dropped.append(raw[:70])
    return rows, dropped


def review_link(row: dict) -> str:
    if row["label"] == "retracted":
        return f'https://api.crossref.org/works?filter=updates:{row["doi"]}  (expect a retraction notice)'
    if row["label"] == "ok":
        return f'https://doi.org/{row["doi"]}  (expect a real paper, no notice)'
    return "search the title on Google Scholar: expect nothing"


async def build(n: int, out: Path) -> int:
    async with make_client() as client:
        retracted = await retracted_candidates(client, n)
        controls = [c for c in [await control_for(client, r) for r in retracted] if c]
        controls += await arxiv_controls(client)
        fabricated, dropped = await fabricated_candidates(client)
    rows = retracted + controls + fabricated
    out.mkdir(parents=True, exist_ok=True)
    (out / "citations.candidates.jsonl").write_text(
        "".join(json.dumps({k: v for k, v in r.items() if not k.startswith("_")}, ensure_ascii=False) + "\n"
                for r in rows), encoding="utf-8")
    lines = ["| label | reference | check |", "|---|---|---|"]
    lines += [f'| {r["label"]} | {r["raw"][:110]} | {review_link(r)} |' for r in rows]
    (out / "candidates.review.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{len(retracted)} retracted, {len(controls)} ok, {len(fabricated)} fabricated -> {out}")
    for d in dropped:
        print("dropped (a registry knows it, or could not be checked):", d)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--retracted", type=int, default=25)
    ap.add_argument("--out", type=Path, default=Path("eval"))
    args = ap.parse_args()
    return asyncio.run(build(args.retracted, args.out))


if __name__ == "__main__":
    sys.exit(main())
