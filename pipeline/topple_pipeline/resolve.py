"""Stage 3: find each reference in OpenAlex, Crossref and PubMed.

Hard rule: `not_found` only on positive evidence. Everything else that fails
(books, odd formats, any registry or network error) is `unresolved`.
"""

from __future__ import annotations

import html
import logging
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from dataclasses import asdict, dataclass
from difflib import SequenceMatcher
from typing import Literal
from urllib.parse import quote, unquote

import httpx

from topple_pipeline.config import contact_email
from topple_pipeline.extract import RefInput
from topple_pipeline.http import UpstreamError, get_json, openalex_params, polite_params
from topple_pipeline.store import Store

log = logging.getLogger(__name__)

CACHE_TTL = timedelta(hours=24)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def cache_fresh(value: dict, now: datetime) -> bool:
    """True when a cached value carries a parseable `cached_at` under 24 h old."""
    raw = value.get("cached_at")
    if not isinstance(raw, str):
        return False
    try:
        at = datetime.fromisoformat(raw)
    except ValueError:
        return False
    if at.tzinfo is None:
        return False
    return timedelta(0) <= now - at < CACHE_TTL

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

_DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")


def normalise_doi(doi: str) -> str | None:
    """Return a clean DOI or None when the string cannot be a DOI."""
    d = doi.strip().strip("\"'<>,; \t\n").strip()
    d = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", d, flags=re.I)
    d = unquote(d)
    d = re.split(r"[?#]", d, maxsplit=1)[0]
    d = re.sub(r"\s+", "", d)
    while d:
        if d[-1] in ".,;":
            d = d[:-1]
        elif d[-1] == ")" and d.count(")") > d.count("("):
            d = d[:-1]
        else:
            break
    return d if _DOI_RE.match(d) else None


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


# Publishers rename a retracted work ("RETRACTED ARTICLE: ..."). The notice that retracts it
# ("Retraction Note: ...") is a different record with almost the same title.
_RETRACTED_PREFIX = re.compile(r"^\s*retracted(\s+article)?\s*:\s*", re.IGNORECASE)
_NOTICE_PREFIX = re.compile(r"^\s*retraction(\s+(note|notice))?\s*:", re.IGNORECASE)


def _work_title(t: str) -> str:
    """The title the work had before it was retracted, normalised."""
    return _norm_title(_RETRACTED_PREFIX.sub("", t))


def _similar(a: str, b: str) -> float:
    """How alike a cited title `a` and a registry title `b` are."""
    if _NOTICE_PREFIX.match(b) and not _NOTICE_PREFIX.match(a):
        return 0.0
    na, nb = _work_title(a), _work_title(b)
    if not na or not nb:
        return 0.0
    return SequenceMatcher(None, na, nb).ratio()


# "<data file or supplement>. In: <work it belongs to>"
_PART_OF = re.compile(r"[.\])]\s+in:\s+", re.IGNORECASE)


def _containing_title(title: str) -> str | None:
    parts = _PART_OF.split(title)
    return parts[-1] if len(parts) > 1 and _title_ok(parts[-1]) else None


def _first_author_opens(raw: str, m: dict) -> bool:
    """The printed reference starts with the registry record's first author's surname."""
    authors = m.get("author")
    a0 = authors[0] if isinstance(authors, list) and authors else None
    family = a0.get("family") if isinstance(a0, dict) else None
    if not isinstance(family, str) or not family.strip():
        return False
    number = r"\W*(?:\d+\W+)?"  # "19. ", "[19] "
    return re.match(number + re.escape(family.strip()) + r"\b", raw, re.IGNORECASE) is not None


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
    a0 = auth[0] if isinstance(auth, list) and auth else None
    author = a0.get("author") if isinstance(a0, dict) else None
    first = author.get("display_name") if isinstance(author, dict) else None
    doi = w.get("doi")
    doi = (normalise_doi(doi) if isinstance(doi, str) else None) or doi_hint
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
    a0 = authors[0] if isinstance(authors, list) and authors else None
    fam = a0.get("family") if isinstance(a0, dict) else None
    doi = m.get("DOI")
    doi = (normalise_doi(doi) if isinstance(doi, str) else None) or doi_hint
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
# or an unexpected response shape influenced the verdict, so transient failures
# are retried on the next run. Shape surprises are raised as UpstreamError.

def _oa_work(w: dict | None) -> dict | None:
    if w is None:
        return None
    if not isinstance(w.get("id"), str) and not isinstance(w.get("title"), str):
        raise UpstreamError("openalex returned an unexpected work shape")
    return w


def _cr_work(c: dict | None) -> dict | None:
    if c is None:
        return None
    m = c.get("message")
    if not isinstance(m, dict) or not (m.get("DOI") or m.get("title")):
        raise UpstreamError("crossref returned an unexpected work shape")
    return m


async def _by_doi(client: httpx.AsyncClient, ref: RefInput, doi: str) -> tuple[Resolved, bool]:
    q = _quote(doi)
    upstream_error = False
    try:
        w = _oa_work(await get_json(client, f"{OPENALEX}/doi:{q}", openalex_params()))
        if w is not None:
            return _from_openalex(ref, w, doi), True
    except UpstreamError:
        upstream_error = True
    try:
        m = _cr_work(await get_json(client, f"{CROSSREF}/{q}", polite_params()))
        if m is not None:
            return _from_crossref(ref, m, doi), True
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
    params = {"ids": pmid, "format": "json", "tool": "topple"}
    email = contact_email()
    if email:
        params["email"] = email
    try:
        data = await get_json(client, IDCONV, params)
    except UpstreamError:
        return _plain(ref, "unresolved"), False
    recs = data.get("records") if data else None
    rec = recs[0] if isinstance(recs, list) and recs and isinstance(recs[0], dict) else None
    if rec is None:
        return _plain(ref, "unresolved"), False
    if rec.get("status") == "error":
        msg = rec.get("errmsg")
        if isinstance(msg, str) and "invalid" in msg.lower():
            return _plain(ref, "not_found"), True
        # e.g. a valid PMID that is simply not in PMC
        return _plain(ref, "unresolved"), True
    doi = normalise_doi(rec["doi"]) if isinstance(rec.get("doi"), str) else None
    if doi is None:
        return _plain(ref, "unresolved"), True
    res, cacheable = await _by_doi(client, ref, doi.lower())
    if res.found == "not_found":
        # PubMed knows this paper, so a missing DOI record proves nothing.
        res = _plain(ref, "unresolved", res.doi)
    return res, cacheable


def _title_ok(t: str) -> bool:
    """Short or generic titles cannot be verified by title search."""
    return len(t.split()) >= 4 and len(_norm_title(t)) >= 20


def _year_ok(ref: RefInput, y: int | None) -> bool:
    # A hit with no year is accepted: the 0.9 title match still has to hold.
    return ref.year is None or y is None or abs(y - ref.year) <= 1


async def _by_title(client: httpx.AsyncClient, ref: RefInput, title: str) -> tuple[Resolved, bool]:
    hit, upstream_error = await _title_search(client, ref, title)
    if hit is not None:
        return hit, True
    if upstream_error:
        return _plain(ref, "unresolved"), False
    if ref.kind == "journal_article" and ref.title and ref.year and ref.venue:
        return _plain(ref, "not_found"), False
    return _plain(ref, "unresolved"), False


async def _title_search(client: httpx.AsyncClient, ref: RefInput, title: str) -> tuple[Resolved | None, bool]:
    """(matching record or None, whether a registry error or shape surprise got in the way)."""
    upstream_error = False
    params: dict = {"search": title, "per_page": 5}
    if ref.year:
        params["filter"] = f"publication_year:{ref.year - 1}-{ref.year + 1}"
    try:
        data = await get_json(client, OPENALEX, openalex_params(params))
        results = data.get("results") if data else None
        if not isinstance(results, list):
            raise UpstreamError("openalex search returned no result list")
        for w in results:
            if isinstance(w, dict) and isinstance(w.get("title"), str) and _similar(title, w["title"]) >= MATCH_THRESHOLD:
                hit = _from_openalex(ref, w)
                if _year_ok(ref, hit.year):
                    return hit, False
    except UpstreamError:
        upstream_error = True
    try:
        data = await get_json(client, CROSSREF, polite_params({"query.bibliographic": ref.raw or title, "rows": 3}))
        msg = data.get("message") if data else None
        items = msg.get("items") if isinstance(msg, dict) else None
        if not isinstance(items, list):
            raise UpstreamError("crossref search returned no item list")
        for m in items:
            t = m.get("title") if isinstance(m, dict) else None
            if isinstance(t, list) and t and isinstance(t[0], str) and _similar(title, t[0]) >= MATCH_THRESHOLD:
                hit = _from_crossref(ref, m)
                if _year_ok(ref, hit.year):
                    return hit, False
        # Nothing has the whole title. If it names a part of a work, accept that work, but only
        # when the same first author wrote it: anyone can print "In:" before a real title.
        work = _containing_title(title)
        for m in items if work else []:
            t = m.get("title") if isinstance(m, dict) else None
            if (isinstance(t, list) and t and isinstance(t[0], str) and _similar(work, t[0]) >= MATCH_THRESHOLD
                    and _first_author_opens(ref.raw or "", m)):
                hit = _from_crossref(ref, m)
                if _year_ok(ref, hit.year):
                    return hit, False
    except UpstreamError:
        upstream_error = True
    return None, upstream_error


RAW_MIN_CHARS = 40


async def _by_raw(client: httpx.AsyncClient, ref: RefInput) -> Resolved:
    """No DOI, PMID or usable title: ask Crossref about the printed reference text.

    A hit counts only if its title appears inside that text, so a loose bibliographic
    match is never taken as the source. Never "not_found": a miss is just unresolved.
    """
    raw = ref.raw or ""
    if len(raw) < RAW_MIN_CHARS:
        return _plain(ref, "unresolved")
    try:
        data = await get_json(client, CROSSREF, polite_params({"query.bibliographic": raw, "rows": 3}))
    except UpstreamError:
        return _plain(ref, "unresolved")
    msg = data.get("message") if data else None
    items = msg.get("items") if isinstance(msg, dict) else None
    norm_raw = _norm_title(raw)
    # Titles exactly as registered first, so a reference to a retraction notice finds the notice;
    # then without a "RETRACTED" prefix, which a reference printed earlier will not carry.
    for as_compared in (_norm_title, _work_title):
        for m in items if isinstance(items, list) else []:
            t = m.get("title") if isinstance(m, dict) else None
            if isinstance(t, list) and t and isinstance(t[0], str) and _title_ok(t[0]) and as_compared(t[0]) in norm_raw:
                return _from_crossref(ref, m)
    return _plain(ref, "unresolved")


# ---- entry point ---------------------------------------------------------

def _normalise_pmid(pmid: str) -> str | None:
    p = re.sub(r"^pmid:?", "", re.sub(r"\s+", "", pmid), flags=re.I)
    return p if p.isdigit() else None


def _target(ref: RefInput) -> tuple[str, str] | None:
    """(mode, cache key); None when nothing usable can be looked up."""
    if ref.doi:
        doi = normalise_doi(ref.doi)
        if doi:
            return "doi", doi.lower()
    if ref.pmid:
        pmid = _normalise_pmid(ref.pmid)
        if pmid:
            return "pmid", f"pmid:{pmid}"
    if ref.title and _title_ok(ref.title):
        return "title", _title_key(ref)
    return None


def _title_key(ref: RefInput) -> str:
    venue = 1 if ref.venue else 0
    return f"title:{_norm_title(ref.title or '')}|{ref.year}|{ref.kind}|{venue}"


def _from_cache(store: Store, key: str, ref: RefInput) -> Resolved | None:
    hit = store.cache_get("resolve", key)
    if hit is not None and cache_fresh(hit, utcnow()):
        try:
            hit.pop("cached_at", None)
            hit["ref_id"] = ref.id
            hit["label"] = hit.get("label") or ref.raw[:40]
            return Resolved(**hit)
        except TypeError:
            log.warning("ignoring malformed resolve cache entry")
    return None


def _remember(store: Store, key: str, ref: RefInput, res: Resolved) -> None:
    d = asdict(res)
    if d["label"] == ref.raw[:40]:
        d["label"] = None  # raw fallback is per-reference
    d["cached_at"] = utcnow().isoformat()
    store.cache_put("resolve", key, d)


async def _title_fallback(client: httpx.AsyncClient, store: Store, ref: RefInput, res: Resolved) -> Resolved:
    """The extracted DOI/PMID is untrusted (a typo, mangled text): before calling a reference
    not found, look for its title. Found -> found (with the matched record's DOI); a clean search
    with no match -> keep not_found (identifier and title agree); a registry problem -> unresolved."""
    key = _title_key(ref)
    hit = _from_cache(store, key, ref)
    if hit is not None and hit.found == "found":
        return hit
    found, upstream_error = await _title_search(client, ref, ref.title or "")
    if found is not None:
        _remember(store, key, ref, found)
        return found
    if upstream_error:
        return _plain(ref, "unresolved", res.doi)
    return res


async def resolve_reference(client: httpx.AsyncClient, store: Store, ref: RefInput) -> Resolved:
    try:
        target = _target(ref)
        if target is None:
            return await _by_raw(client, ref)
        mode, key = target
        res = _from_cache(store, key, ref)
        if res is None:
            if mode == "pmid":
                res, cacheable = await _by_pmid(client, ref, key[5:])
            elif mode == "title":
                res, cacheable = await _by_title(client, ref, ref.title or "")
            else:
                res, cacheable = await _by_doi(client, ref, key)
            if cacheable:
                _remember(store, key, ref, res)
        if mode != "title" and res.found == "not_found" and ref.title and _title_ok(ref.title):
            res = await _title_fallback(client, store, ref, res)
        return res
    except Exception as e:  # never raise to the caller; log the type only
        log.warning("resolve failed for %s: %s", ref.id, type(e).__name__)
        return _plain(ref, "unresolved")
