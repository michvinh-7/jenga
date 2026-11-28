"""Stage 3: find each reference in OpenAlex, Crossref and PubMed.

Hard rule: `not_found` only on positive evidence. Everything else that fails
(books, odd formats, any registry or network error) is `unresolved`.
"""

from __future__ import annotations

import html
import logging
import re
import unicodedata
from dataclasses import asdict, dataclass
from difflib import SequenceMatcher
from typing import Literal
from urllib.parse import quote

import httpx

from jenga_pipeline.config import get_settings
from jenga_pipeline.extract import RefInput
from jenga_pipeline.http import UpstreamError, get_json, polite_params
from jenga_pipeline.store import Store

log = logging.getLogger(__name__)

OPENALEX = "https://api.openalex.org/works"
CROSSREF = "https://api.crossref.org/works"
IDCONV = "https://www.ncbi.nlm.nih.gov/pmc/utils/idconv/v1.0/"
HANDLES = "https://doi.org/api/handles"
MATCH_THRESHOLD = 0.9
MAX_ABSTRACT = 6000
MAX_TITLE = 500


@dataclass
class Resolved:
    ref_id: str
    found: Literal["found", "not_found", "unresolved"]
    doi: str | None
    title: str | None
    year: int | None
    abstract: str | None
    label: str
    openalex_is_retracted: bool | None = None


# ---- small helpers -------------------------------------------------------

def normalise_doi(doi: str) -> str:
    d = doi.strip()
    d = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", d, flags=re.I)
    return d.strip().rstrip(".,;)").strip()


def _quote(doi: str) -> str:
    return quote(doi, safe="/()")


def _clean(v: object, limit: int) -> str | None:
    if not isinstance(v, str):
        return None
    s = "".join(c for c in v if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Cf"))
    s = re.sub(r"\s+", " ", s).strip()
    return s[:limit] or None


def _year(v: object) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) and 1000 <= v <= 2200 else None


def _norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9]", "", t.lower())


def _similar(a: str, b: str) -> float:
    na, nb = _norm_title(a), _norm_title(b)
    if not na or not nb:
        return 0.0
    return SequenceMatcher(None, na, nb).ratio()


def _inverted_abstract(idx: object) -> str | None:
    if not isinstance(idx, dict) or not idx:
        return None
    slots: dict[int, str] = {}
    for word, positions in idx.items():
        if not isinstance(positions, list):
            continue
        for p in positions:
            if isinstance(p, int) and 0 <= p < 100_000:
                slots[p] = str(word)
    return _clean(" ".join(slots[p] for p in sorted(slots)), MAX_ABSTRACT)


def _jats_abstract(raw: object) -> str | None:
    if not isinstance(raw, str):
        return None
    return _clean(html.unescape(re.sub(r"<[^>]+>", " ", raw)), MAX_ABSTRACT)


def _surname(name: object) -> str | None:
    if not isinstance(name, str) or not name.strip():
        return None
    return name.split()[-1]


def _label(ref: RefInput, surname: str | None, year: int | None) -> str:
    if surname and year:
        return f"{surname} {year}"
    return ref.raw[:40]


def _from_openalex(ref: RefInput, w: dict, doi_hint: str | None = None) -> Resolved:
    year = _year(w.get("publication_year"))
    auth = w.get("authorships")
    first = auth[0].get("author", {}).get("display_name") if isinstance(auth, list) and auth and isinstance(auth[0], dict) else None
    doi = w.get("doi")
    doi = normalise_doi(doi) if isinstance(doi, str) and doi else doi_hint
    ret = w.get("is_retracted")
    return Resolved(
        ref_id=ref.id, found="found", doi=doi.lower() if doi else None,
        title=_clean(w.get("title"), MAX_TITLE), year=year,
        abstract=_inverted_abstract(w.get("abstract_inverted_index")),
        label=_label(ref, _surname(first), year),
        openalex_is_retracted=ret if isinstance(ret, bool) else None,
    )


def _from_crossref(ref: RefInput, m: dict, doi_hint: str | None = None) -> Resolved:
    titles = m.get("title")
    title = titles[0] if isinstance(titles, list) and titles else None
    year = None
    try:
        year = _year(m["issued"]["date-parts"][0][0])
    except (KeyError, IndexError, TypeError):
        pass
    authors = m.get("author")
    fam = authors[0].get("family") if isinstance(authors, list) and authors and isinstance(authors[0], dict) else None
    doi = m.get("DOI")
    doi = normalise_doi(doi) if isinstance(doi, str) and doi else doi_hint
    return Resolved(
        ref_id=ref.id, found="found", doi=doi.lower() if doi else None,
        title=_clean(title, MAX_TITLE), year=year, abstract=_jats_abstract(m.get("abstract")),
        label=_label(ref, _surname(fam), year),
    )


def _plain(ref: RefInput, found: str, doi: str | None = None) -> Resolved:
    return Resolved(ref_id=ref.id, found=found, doi=doi, title=None, year=None,
                    abstract=None, label=ref.raw[:40])  # type: ignore[arg-type]


# ---- lookups -------------------------------------------------------------
# Each returns (Resolved, cacheable). cacheable is False when an UpstreamError
# influenced the verdict, so transient failures are retried on the next run.

async def _by_doi(client: httpx.AsyncClient, ref: RefInput, doi: str) -> tuple[Resolved, bool]:
    q = _quote(doi)
    upstream_error = False
    try:
        w = await get_json(client, f"{OPENALEX}/doi:{q}", polite_params())
        if w is not None:
            return _from_openalex(ref, w, doi), True
    except UpstreamError:
        upstream_error = True
    try:
        c = await get_json(client, f"{CROSSREF}/{q}", polite_params())
        if c is not None and isinstance(c.get("message"), dict):
            return _from_crossref(ref, c["message"], doi), True
    except UpstreamError:
        upstream_error = True
    if upstream_error:
        # Any registry error means we cannot claim positive evidence.
        return _plain(ref, "unresolved", doi), False
    # Both registries said 404. DataCite DOIs (arXiv, Zenodo) can be missing from
    # both, so ask the DOI Handle API before calling it not found.
    try:
        h = await get_json(client, f"{HANDLES}/{q}")
    except UpstreamError:
        return _plain(ref, "unresolved", doi), False
    if h is None:
        return _plain(ref, "not_found", doi), True
    code = h.get("responseCode")
    if code == 100:
        return _plain(ref, "not_found", doi), True
    return _plain(ref, "unresolved", doi), code == 1


async def _by_pmid(client: httpx.AsyncClient, ref: RefInput, pmid: str) -> tuple[Resolved, bool]:
    params = {"ids": pmid, "format": "json", "tool": "jenga"}
    email = get_settings().contact_email
    if email:
        params["email"] = email
    try:
        data = await get_json(client, IDCONV, params)
    except UpstreamError:
        return _plain(ref, "unresolved"), False
    recs = data.get("records") if data else None
    rec = recs[0] if isinstance(recs, list) and recs and isinstance(recs[0], dict) else None
    if rec is None:
        return _plain(ref, "unresolved"), True
    if rec.get("status") == "error":
        return _plain(ref, "not_found"), True
    doi = rec.get("doi")
    if not isinstance(doi, str) or not normalise_doi(doi):
        return _plain(ref, "unresolved"), True
    res, cacheable = await _by_doi(client, ref, normalise_doi(doi).lower())
    if res.found == "not_found":
        # PubMed knows this paper, so a missing DOI record proves nothing.
        res = _plain(ref, "unresolved", res.doi)
    return res, cacheable


async def _by_title(client: httpx.AsyncClient, ref: RefInput, title: str) -> tuple[Resolved, bool]:
    upstream_error = False
    params: dict = {"search": title, "per_page": 5}
    if ref.year:
        params["filter"] = f"publication_year:{ref.year - 1}-{ref.year + 1}"
    try:
        data = await get_json(client, OPENALEX, polite_params(params))
        for w in (data or {}).get("results") or []:
            if isinstance(w, dict) and isinstance(w.get("title"), str) and _similar(title, w["title"]) >= MATCH_THRESHOLD:
                return _from_openalex(ref, w), True
    except UpstreamError:
        upstream_error = True
    try:
        data = await get_json(client, CROSSREF, polite_params({"query.bibliographic": ref.raw or title, "rows": 3}))
        items = ((data or {}).get("message") or {}).get("items") or []
        for m in items:
            t = m.get("title") if isinstance(m, dict) else None
            if isinstance(t, list) and t and isinstance(t[0], str) and _similar(title, t[0]) >= MATCH_THRESHOLD:
                return _from_crossref(ref, m), True
    except UpstreamError:
        upstream_error = True
    if upstream_error:
        return _plain(ref, "unresolved"), False
    if ref.kind == "journal_article" and ref.title and ref.year and ref.venue:
        return _plain(ref, "not_found"), True
    return _plain(ref, "unresolved"), True


# ---- entry point ---------------------------------------------------------

def _cache_key(ref: RefInput) -> str | None:
    if ref.doi and normalise_doi(ref.doi):
        return normalise_doi(ref.doi).lower()
    if ref.pmid and ref.pmid.strip():
        return f"pmid:{ref.pmid.strip()}"
    if ref.title and _norm_title(ref.title):
        return f"title:{_norm_title(ref.title)}|{ref.year}"
    return None


async def resolve_reference(client: httpx.AsyncClient, store: Store, ref: RefInput) -> Resolved:
    try:
        key = _cache_key(ref)
        if key is None:
            return _plain(ref, "unresolved")
        hit = store.cache_get("resolve", key)
        if hit is not None:
            try:
                hit["ref_id"] = ref.id
                if hit.get("found") != "found":
                    hit["label"] = ref.raw[:40]
                return Resolved(**hit)
            except TypeError:
                log.warning("ignoring malformed resolve cache entry")
        if key.startswith("pmid:"):
            res, cacheable = await _by_pmid(client, ref, key[5:])
        elif key.startswith("title:"):
            res, cacheable = await _by_title(client, ref, ref.title or "")
        else:
            res, cacheable = await _by_doi(client, ref, key)
        if cacheable:
            store.cache_put("resolve", key, asdict(res))
        return res
    except Exception as e:  # never raise to the caller; log the type only
        log.warning("resolve failed for %s: %s", ref.id, type(e).__name__)
        return _plain(ref, "unresolved")
