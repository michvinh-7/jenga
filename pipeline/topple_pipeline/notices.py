"""Stage 4: ask Crossref (which includes Retraction Watch) about notices.

Hard rules: a known retraction is never hidden (OpenAlex's flag survives a
Crossref outage), and a paper is only marked retracted/concern/corrected on
positive evidence from a well-formed answer.

Known limit: a later reinstatement, or a retracted retraction notice, is not
tracked; a retraction notice found in Crossref always counts.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Literal

import httpx
from topple_core.schema import Node

from topple_pipeline import http as _http
from topple_pipeline import resolve as _resolve
from topple_pipeline.http import UpstreamError, get_json, polite_params
from topple_pipeline.resolve import Resolved, normalise_doi
from topple_pipeline.store import Store

log = logging.getLogger(__name__)

CROSSREF = "https://api.crossref.org/works"
ROWS = 100
Status = Literal["ok", "corrected", "concern", "retracted"]
_RANK: dict[str, int] = {"ok": 0, "corrected": 1, "concern": 2, "retracted": 3}
_TYPES: dict[str, Status] = {
    "retraction": "retracted",
    "withdrawal": "retracted",
    "removal": "retracted",
    "partial_retraction": "concern",
    "expression_of_concern": "concern",
    "expression-of-concern": "concern",
    "correction": "corrected",
    "erratum": "corrected",
    "corrigendum": "corrected",
}
_PREFIX = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.I)


@dataclass
class NoticeResult:
    status: Status
    notice_url: str | None
    checked: bool


class _Shape(Exception):
    pass


def _same_doi(value: object, doi: str) -> bool:
    return isinstance(value, str) and _PREFIX.sub("", value.strip()).lower() == doi


def _worst(items: list, doi: str) -> tuple[Status, str | None]:
    best: Status = "ok"
    url: str | None = None
    for item in items:
        if not isinstance(item, dict):
            continue
        nd = item.get("DOI")
        updates = item.get("update-to")
        if not isinstance(nd, str) or not nd.strip() or not isinstance(updates, list):
            continue
        for u in updates:
            if not isinstance(u, dict) or not _same_doi(u.get("DOI"), doi):
                continue
            typ = u.get("type")
            status = _TYPES.get(typ.strip().lower()) if isinstance(typ, str) else None
            if status and _RANK[status] > _RANK[best]:
                best = status
                url = "https://doi.org/" + _PREFIX.sub("", nd.strip()).lower()
    return best, url


async def _crossref(client: httpx.AsyncClient, doi: str) -> tuple[Status, str | None, bool]:
    """(status, notice_url, complete). An incomplete page can only be decisive
    when it already shows a retraction."""
    data = await get_json(client, CROSSREF, polite_params({"filter": f"updates:{doi}", "rows": ROWS}))
    msg = data.get("message") if isinstance(data, dict) else None
    items = msg.get("items") if isinstance(msg, dict) else None
    if not isinstance(items, list):
        raise _Shape("crossref notices response has no item list")
    status, url = _worst(items, doi)
    total = msg.get("total-results")
    if isinstance(total, int) and not isinstance(total, bool):
        complete = total <= len(items)
    else:
        complete = len(items) < ROWS
    return status, url, complete or status == "retracted"


def _cached(value: dict | None) -> tuple[Status, str | None] | None:
    if value is None or not _resolve.cache_fresh(value, _resolve.utcnow()):
        return None
    status, url = value.get("status"), value.get("notice_url")
    if status not in _RANK or value.get("checked") is not True:
        return None
    if url is not None and not isinstance(url, str):
        return None
    return status, url  # type: ignore[return-value]


def _with_openalex(status: Status, url: str | None, checked: bool, oa: bool | None) -> NoticeResult:
    if oa is True:
        status = "retracted"
    return NoticeResult(status, url, checked)


async def check_notices(
    client: httpx.AsyncClient, store: Store, doi: str, openalex_is_retracted: bool | None = None
) -> NoticeResult:
    oa = openalex_is_retracted
    try:
        return await _check(client, store, doi, oa)
    except Exception as e:  # never raise; log the type only
        log.warning("notice check failed: %s", type(e).__name__)
        return _with_openalex("ok", None, False, oa)


async def _check(
    client: httpx.AsyncClient, store: Store, doi: str, oa: bool | None
) -> NoticeResult:
    clean = normalise_doi(doi) if isinstance(doi, str) else None
    # A comma separates Crossref filters, so such a DOI cannot be queried (P20).
    if clean is None or "," in clean:
        return _with_openalex("ok", None, False, oa)
    key = clean.lower()
    hit = _cached(store.cache_get("notices", key))
    if hit is not None:
        return _with_openalex(hit[0], hit[1], True, oa)
    try:
        try:
            status, url, complete = await _crossref(client, key)
        except UpstreamError:  # get_json already retried once; a rate-limited burst often clears after a pause
            await _http.retry_sleep(_http.RETRY_DELAY * 3)
            status, url, complete = await _crossref(client, key)
    except (UpstreamError, _Shape) as e:
        log.warning("notice check unavailable: %s", type(e).__name__)
        return _with_openalex("ok", None, False, oa)
    if complete:
        store.cache_put("notices", key, {"status": status, "notice_url": url, "checked": True,
                                         "cached_at": _resolve.utcnow().isoformat()})
    return _with_openalex(status, url, complete, oa)


def citation_node(resolved: Resolved, notice: NoticeResult | None) -> Node:
    evidence: dict[str, str] = {}
    if resolved.found != "found":
        if resolved.reason:
            evidence["lookup_reason"] = resolved.reason
        evidence.update(resolved.lookup or {})
    if resolved.found == "not_found":
        status = "not_found"
    elif resolved.found == "unresolved":
        status = "unresolved"
    elif notice is None:
        status = "ok"
    else:
        status = notice.status
        if notice.notice_url:
            evidence["notice_url"] = notice.notice_url
        if not notice.checked and status == "ok":
            evidence["notice_check"] = "unavailable"
    return Node(id=resolved.ref_id, layer="citation", label=resolved.label, status=status,
                doi=resolved.doi, evidence=evidence or None)
