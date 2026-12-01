"""Number check for Topple Live: is each figure in a claim actually in the evidence?

A citation can be real and on-topic while the statistic attached to it is invented ("improves exam
scores by 45%"). Grading judges support in words; this deterministic check looks for the claim's
figures (percentages, ratios, counts, p-values) in the abstracts of the sources that support it.
No model is involved, so a "not found" is never a hallucination of the checker itself.

It doesn't change the verdict or the tower score (those stay identical to the web tower's engine);
it adds a flag the extension shows next to the claim.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# A number with an optional unit that makes it a statistic. Thousands separators ("1,200") are
# allowed; a decimal comma is not (scientific abstracts use points).
_NUM = re.compile(
    r"(?<![\w.,/-])"
    r"(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)"
    r"(?:\s?(?P<unit>%|percent\b|per\s?cent\b|percentage\s+points?\b|-?fold\b|times\b|x\b|×))?",
    re.IGNORECASE,
)
# Citation parts that hold numbers but aren't findings: DOIs, PMIDs, URLs, and "(Smith 2020)" style
# parentheticals.
_DOI = re.compile(r"\b(?:doi:\s*|https?://\S*doi\.org/)?10\.\d{4,9}/\S+", re.IGNORECASE)
_URL = re.compile(r"https?://\S+", re.IGNORECASE)
_PMID = re.compile(r"\bPMID:?\s*\d+", re.IGNORECASE)
_CITE_PAREN = re.compile(r"\([^()]*\b(?:1[89]\d\d|20\d\d)[a-z]?\b[^()]*\)")
_YEAR = re.compile(r"^(?:1[89]\d\d|20\d\d)$")
TOLERANCE = 1e-9


@dataclass(frozen=True)
class Figure:
    text: str     # as written in the claim, e.g. "45%"
    value: float
    percent: bool  # written as a percentage (45% can also appear as 0.45)


def _strip_citations(text: str) -> str:
    for pat in (_DOI, _URL, _PMID, _CITE_PAREN):
        text = pat.sub(" ", text)
    return text


def figures(text: str, *, claim: bool = True) -> list[Figure]:
    """The statistics in `text`. For a claim, citation numbers and bare years are left out; for an
    abstract (claim=False) everything numeric counts, so a match is never missed."""
    if claim:
        text = _strip_citations(text)
    out: list[Figure] = []
    seen: set[tuple[float, bool]] = set()
    for m in _NUM.finditer(text):
        raw = m.group("num")
        unit = (m.group("unit") or "").lower()
        if claim and not unit and _YEAR.match(raw):
            continue  # "in 2019": a date, not a finding
        value = float(raw.replace(",", ""))
        percent = unit.startswith(("%", "percent", "per"))
        key = (value, percent)
        if key in seen:
            continue
        seen.add(key)
        out.append(Figure(m.group(0).strip(), value, percent))
    return out


def _same(a: Figure, b: Figure) -> bool:
    if abs(a.value - b.value) <= TOLERANCE * max(1.0, abs(a.value)):
        return True
    # 45% in the claim may be written 0.45 in the abstract, and the other way round.
    if a.percent and not b.percent and abs(a.value / 100 - b.value) <= TOLERANCE:
        return True
    if b.percent and not a.percent and abs(b.value / 100 - a.value) <= TOLERANCE:
        return True
    return False


def check(claim_text: str, sources: dict[str, str]) -> dict:
    """`sources`: source id -> abstract, only for sources graded supported or partly.

    Returns {"status": ..., "figures": [{"text", "found_in": [ids]}]} where status is
    "no_figures" (nothing to check), "no_support" (no supporting abstract to check against),
    "confirmed" (every figure is in some supporting abstract) or "unconfirmed" (at least one isn't).
    """
    wanted = figures(claim_text)
    if not wanted:
        return {"status": "no_figures", "figures": []}
    in_source = {sid: figures(abstract, claim=False) for sid, abstract in sources.items() if abstract}
    rows = [{"text": f.text, "found_in": sorted(sid for sid, fs in in_source.items() if any(_same(f, g) for g in fs))}
            for f in wanted]
    if not in_source:
        status = "no_support"
    elif all(r["found_in"] for r in rows):
        status = "confirmed"
    else:
        status = "unconfirmed"
    return {"status": status, "figures": rows}
