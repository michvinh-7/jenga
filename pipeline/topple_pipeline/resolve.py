"""Stage 3: find each reference in OpenAlex, Crossref and PubMed.

Hard rule: `not_found` only on positive evidence. Everything else that fails
(books, odd formats, any registry or network error) is `unresolved`.
"""

from __future__ import annotations

import asyncio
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
IDCONV = "https://pmc.ncbi.nlm.nih.gov/tools/idconv/api/v1/articles/"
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
    reason: str | None = None  # why it could not be looked up; None when found
    lookup: dict | None = None  # this reference as printed and as extracted; never cached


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


def _plain(ref: RefInput, found: str, doi: str | None = None, reason: str | None = None) -> Resolved:
    return Resolved(ref_id=ref.id, found=found, doi=doi, title=None, year=None,
                    abstract=None, label=ref.raw[:40], reason=reason)  # type: ignore[arg-type]


def _registry_error(errors: list[str]) -> str:
    # UpstreamError messages name only the host and status, never a URL or key.
    return "Registry error: " + "; ".join(dict.fromkeys(errors))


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
    errors: list[str] = []
    try:
        w = _oa_work(await get_json(client, f"{OPENALEX}/doi:{q}", openalex_params()))
        if w is not None:
            return _from_openalex(ref, w, doi), True
    except UpstreamError as e:
        errors.append(str(e))
    try:
        m = _cr_work(await get_json(client, f"{CROSSREF}/{q}", polite_params()))
        if m is not None:
            return _from_crossref(ref, m, doi), True
    except UpstreamError as e:
        errors.append(str(e))
    if errors:
        # Any registry error means we cannot claim positive evidence.
        return _plain(ref, "unresolved", doi, _registry_error(errors)), False
    # Both registries said 404. DataCite DOIs (arXiv, Zenodo) can be missing from
    # both, so ask the DOI Handle API before calling it not found.
    try:
        h = await get_json(client, f"{HANDLES}/{q}")
    except UpstreamError as e:
        return _plain(ref, "unresolved", doi, _registry_error([str(e)])), False
    code = None if h is None else h.get("responseCode")
    if h is None or code == 100:
        return _plain(ref, "not_found", doi, "The DOI is not registered"), True
    why = ("The DOI is registered, but neither OpenAlex nor Crossref has it" if code == 1
           else "The DOI resolver gave an unexpected answer")
    return _plain(ref, "unresolved", doi, why), code == 1


def _is_the_reference(ref: RefInput, hit: Resolved) -> bool:
    """A mistyped PMID is still some paper's PMID, so the record has to agree with the print."""
    if not hit.title or not _year_ok(ref, hit.year):
        return False
    if ref.title and _similar(ref.title, hit.title) >= MATCH_THRESHOLD:
        return True
    return _title_ok(hit.title) and _work_title(hit.title) in _norm_title(ref.raw)


async def _by_pmid(client: httpx.AsyncClient, ref: RefInput, pmid: str) -> tuple[Resolved, bool]:
    """OpenAlex knows PMIDs from all of PubMed; the ID converter only those in PubMed Central."""
    failed = False
    try:
        w = _oa_work(await get_json(client, f"{OPENALEX}/pmid:{pmid}", openalex_params()))
        if w is not None:
            hit = _from_openalex(ref, w)
            if _is_the_reference(ref, hit):
                return hit, True
    except UpstreamError:
        failed = True
    res, cacheable = await _by_idconv(client, ref, pmid)
    # A miss reached while OpenAlex was failing is retried next time.
    return res, cacheable and (res.found == "found" or not failed)


async def _by_idconv(client: httpx.AsyncClient, ref: RefInput, pmid: str) -> tuple[Resolved, bool]:
    params = {"ids": pmid, "format": "json", "tool": "topple"}
    email = contact_email()
    if email:
        params["email"] = email
    try:
        data = await get_json(client, IDCONV, params)
    except UpstreamError as e:
        return _plain(ref, "unresolved", reason=_registry_error([str(e)])), False
    recs = data.get("records") if data else None
    rec = recs[0] if isinstance(recs, list) and recs and isinstance(recs[0], dict) else None
    if rec is None:
        return _plain(ref, "unresolved", reason="PubMed's ID converter returned no record"), False
    if rec.get("status") == "error":
        msg = rec.get("errmsg")
        if isinstance(msg, str) and "invalid" in msg.lower():
            return _plain(ref, "not_found", reason="PubMed says the PMID is invalid"), True
        # e.g. a valid PMID that is simply not in PMC
        return _plain(ref, "unresolved", reason="PubMed could not convert the PMID (it may not be in PMC)"), True
    doi = normalise_doi(rec["doi"]) if isinstance(rec.get("doi"), str) else None
    if doi is None:
        return _plain(ref, "unresolved", reason="PubMed lists no DOI for the PMID"), True
    res, cacheable = await _by_doi(client, ref, doi.lower())
    if res.found == "not_found":
        # PubMed knows this paper, so a missing DOI record proves nothing.
        res = _plain(ref, "unresolved", res.doi, "PubMed knows the PMID, but its DOI has no record")
    return res, cacheable


def _title_ok(t: str) -> bool:
    """Short or generic titles cannot be verified by title search."""
    return len(t.split()) >= 4 and len(_norm_title(t)) >= 20


def _year_ok(ref: RefInput, y: int | None) -> bool:
    # A hit with no year is accepted: the 0.9 title match still has to hold.
    return ref.year is None or y is None or abs(y - ref.year) <= 1


async def _by_title(client: httpx.AsyncClient, ref: RefInput, title: str) -> tuple[Resolved, bool]:
    hit, errors = await _title_search(client, ref, title)
    if hit is not None:
        return hit, True
    if errors:
        return _plain(ref, "unresolved", reason=_registry_error(errors)), False
    found = "not_found" if ref.kind == "journal_article" and ref.title and ref.year and ref.venue else "unresolved"
    return _plain(ref, found, reason="No record matches the title"), False


async def _title_search(client: httpx.AsyncClient, ref: RefInput, title: str) -> tuple[Resolved | None, list[str]]:
    """(matching record or None, registry errors or shape surprises that got in the way)."""
    errors: list[str] = []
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
                    return hit, []
    except UpstreamError as e:
        errors.append(str(e))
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
                    return hit, []
        # Nothing has the whole title. If it names a part of a work, accept that work, but only
        # when the same first author wrote it: anyone can print "In:" before a real title.
        work = _containing_title(title)
        for m in items if work else []:
            t = m.get("title") if isinstance(m, dict) else None
            if (isinstance(t, list) and t and isinstance(t[0], str) and _similar(work, t[0]) >= MATCH_THRESHOLD
                    and _first_author_opens(ref.raw or "", m)):
                hit = _from_crossref(ref, m)
                if _year_ok(ref, hit.year):
                    return hit, []
    except UpstreamError as e:
        errors.append(str(e))
    return None, errors


RAW_MIN_CHARS = 40


async def _by_raw(client: httpx.AsyncClient, ref: RefInput) -> Resolved:
    """No DOI, PMID or usable title: ask Crossref about the printed reference text.

    A hit counts only if its title appears inside that text, so a loose bibliographic
    match is never taken as the source. Never "not_found": a miss is just unresolved.
    """
    raw = ref.raw or ""
    if len(raw) < RAW_MIN_CHARS:
        return _plain(ref, "unresolved", reason="No DOI, PMID or usable title, and the reference is too short to search")
    try:
        data = await get_json(client, CROSSREF, polite_params({"query.bibliographic": raw, "rows": 3}))
    except UpstreamError as e:
        return _plain(ref, "unresolved", reason=_registry_error([str(e)]))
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
    return _plain(ref, "unresolved", reason="No Crossref title appears in the printed reference")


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
    d.pop("lookup")  # belongs to one paper's reference
    if d["label"] == ref.raw[:40]:
        d["label"] = None  # raw fallback is per-reference
    d["cached_at"] = utcnow().isoformat()
    store.cache_put("resolve", key, d)


async def _title_fallback(client: httpx.AsyncClient, store: Store, ref: RefInput, res: Resolved) -> Resolved:
    """The extracted DOI/PMID is untrusted (a typo, mangled text): before giving up on a reference,
    look for its title. Found -> found (with the matched record's DOI); a clean search
    with no match -> keep not_found (identifier and title agree); a registry problem -> unresolved."""
    key = _title_key(ref)
    hit = _from_cache(store, key, ref)
    if hit is not None and hit.found == "found":
        return hit
    found, errors = await _title_search(client, ref, ref.title or "")
    if found is not None:
        _remember(store, key, ref, found)
        return found
    if errors:
        return _plain(ref, "unresolved", res.doi, _registry_error(errors))
    if res.reason:
        res.reason += "; no record matches the title either"
    return res


MAX_REFERENCE_SHOWN = 600


def _as_searched(ref: RefInput) -> dict:
    """The reference as printed and as extracted, so a miss can be diagnosed and checked by hand."""
    fields = {"reference": ref.raw[:MAX_REFERENCE_SHOWN], "extracted_title": ref.title,
              "extracted_kind": ref.kind, "extracted_year": ref.year,
              "extracted_doi": ref.doi, "extracted_pmid": ref.pmid}
    return {k: v for k, v in fields.items() if v}


async def resolve_reference(client: httpx.AsyncClient, store: Store, ref: RefInput) -> Resolved:
    res = await _resolve(client, store, ref)
    if res.found != "found":
        res.lookup = _as_searched(ref)
    return res


async def _resolve(client: httpx.AsyncClient, store: Store, ref: RefInput) -> Resolved:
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
        # A PMID that leads nowhere says little about the source, so its title is tried too.
        missed = res.found == "not_found" or (mode == "pmid" and res.found == "unresolved")
        if mode != "title" and missed and ref.title and _title_ok(ref.title):
            res = await _title_fallback(client, store, ref, res)
        return res
    except Exception as e:  # never raise to the caller; log the type only
        log.warning("resolve failed for %s: %s", ref.id, type(e).__name__)
        return _plain(ref, "unresolved", reason=f"Lookup failed ({type(e).__name__})")


# ---- abstracts -----------------------------------------------------------

EUROPEPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
ABSTRACT_BATCH = 25  # DOIs per Europe PMC query
ABSTRACT_BUDGET = 20.0  # seconds for all of them; read at call time


async def add_abstracts(client: httpx.AsyncClient, resolved: list[Resolved]) -> None:
    """OpenAlex and Crossref lack many publishers' abstracts, and a source without one cannot be
    graded. Europe PMC holds many biomedical ones. Best effort: on any failure nothing changes."""
    wanted: dict[str, list[Resolved]] = {}
    for r in resolved:
        if r.found == "found" and r.doi and not r.abstract and not re.search(r'["\\]', r.doi):
            wanted.setdefault(r.doi.lower(), []).append(r)
    if not wanted:
        return
    try:
        await asyncio.wait_for(_from_europepmc(client, wanted), ABSTRACT_BUDGET)
    except Exception as e:  # never raise to the caller; log the type only
        log.warning("abstract lookup failed: %s", type(e).__name__)


async def _from_europepmc(client: httpx.AsyncClient, wanted: dict[str, list[Resolved]]) -> None:
    dois = list(wanted)
    for i in range(0, len(dois), ABSTRACT_BATCH):
        query = " OR ".join(f'DOI:"{d}"' for d in dois[i:i + ABSTRACT_BATCH])
        data = await get_json(client, EUROPEPMC, {"query": query, "format": "json",
                                                  "resultType": "core", "pageSize": 100})
        found = data.get("resultList") if data else None
        records = found.get("result") if isinstance(found, dict) else None
        if not isinstance(records, list):
            raise UpstreamError("europe pmc search returned no result list")
        for rec in records:
            doi = rec.get("doi") if isinstance(rec, dict) else None
            text = _jats_abstract(rec.get("abstractText")) if isinstance(doi, str) else None
            for r in wanted.get(doi.lower(), []) if text else []:
                r.abstract = text
