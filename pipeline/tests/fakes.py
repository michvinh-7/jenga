"""A fake outside world: Claude, OpenAlex, Crossref, Handle and idconv behind one MockTransport."""

from __future__ import annotations

import asyncio
import json
import re
from urllib.parse import unquote

import httpx

from topple_pipeline.claude import ClaudeClient, SpendMeter
from topple_pipeline.store import Store


def invert(text: str) -> dict:
    idx: dict[str, list[int]] = {}
    for i, w in enumerate(text.split()):
        idx.setdefault(w, []).append(i)
    return idx


def structure(refs: list[dict], claims: list[dict], conclusions: list[dict], title: str = "A Fake Paper") -> dict:
    return {"title": title, "references": refs, "claims": claims, "conclusions": conclusions}


def ref(key: str, doi: str | None, year: int = 2020, kind: str = "journal_article") -> dict:
    r = {"key": key, "raw": f"Author {year}. Reference {key}. Journal.", "kind": kind, "year": year}
    if doi:
        r["doi"] = doi
    return r


def claim(key: str, text: str, cites: list[tuple[str, str]] = (), kind: str = "cited") -> dict:
    return {"key": key, "text": text, "page": 1, "kind": kind,
            "cites": [{"ref": r, "role": role} for r, role in cites]}


def conclusion(key: str, text: str, rests_on: list[tuple[str, str]] = ()) -> dict:
    return {"key": key, "text": text, "rests_on": [{"claim": c, "role": r} for c, r in rests_on]}


def abstract_for(doi: str) -> str:
    return f"This study of {doi} found that the treatment clearly improved outcomes in adults."


class World:
    """Answers Claude tool calls and registry requests from plain dicts."""

    def __init__(self, extract_answer: dict | list | None = None):
        # a list is consumed one answer per extract call (last one repeats)
        self.extract_answers = extract_answer if isinstance(extract_answer, list) else [extract_answer]
        self.retracted: set[str] = set()      # DOIs with a Crossref retraction notice
        self.unknown: set[str] = set()        # DOIs no registry knows (404 everywhere)
        self.broken: set[str] = set()         # DOIs whose registries answer 503
        self.no_abstract: set[str] = set()
        self.europepmc: dict[str, str] = {}   # DOI -> abstract Europe PMC holds
        self.claude_status: int | None = None  # force an HTTP status on every Claude call
        self.delay = 0.0
        self.calls: list[str] = []
        self.in_flight: dict[str, int] = {}
        self.max_in_flight: dict[str, int] = {}

    # -- bookkeeping ---------------------------------------------------------
    async def _track(self, kind: str):
        self.calls.append(kind)
        self.in_flight[kind] = self.in_flight.get(kind, 0) + 1
        self.max_in_flight[kind] = max(self.max_in_flight.get(kind, 0), self.in_flight[kind])
        await asyncio.sleep(self.delay)

    def _done(self, kind: str) -> None:
        self.in_flight[kind] -= 1

    # -- transport -----------------------------------------------------------
    async def handle(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        if host == "api.anthropic.com":
            return await self._claude(request)
        if host == "api.openalex.org":
            return await self._guard("resolve", lambda: self._openalex(request))
        if host == "api.crossref.org":
            if request.url.params.get("filter", "").startswith("updates:"):
                return await self._guard("check", lambda: self._notices(request))
            return await self._guard("resolve", lambda: self._crossref(request))
        if host == "www.ebi.ac.uk":
            query = request.url.params.get("query", "")
            hits = [{"doi": d, "abstractText": t} for d, t in self.europepmc.items() if f'DOI:"{d}"' in query]
            return httpx.Response(200, json={"resultList": {"result": hits}})
        if host == "doi.org":
            return httpx.Response(404)
        return httpx.Response(404)

    async def _guard(self, kind: str, fn):
        await self._track(kind)
        try:
            return fn()
        finally:
            self._done(kind)

    def _doi_from(self, request: httpx.Request, marker: str) -> str:
        return unquote(request.url.raw_path.decode().split("?")[0]).split(marker, 1)[1].lower()

    def _openalex(self, request: httpx.Request) -> httpx.Response:
        doi = self._doi_from(request, "doi:")
        if doi in self.broken:
            return httpx.Response(503)
        if doi in self.unknown:
            return httpx.Response(404)
        work = {
            "id": f"https://openalex.org/W{abs(hash(doi)) % 10**8}", "doi": f"https://doi.org/{doi}",
            "title": f"Title of {doi}", "publication_year": 2020, "is_retracted": False,
            "authorships": [{"author": {"display_name": "Ann Smith"}}],
        }
        if doi not in self.no_abstract:
            work["abstract_inverted_index"] = invert(abstract_for(doi))
        return httpx.Response(200, json=work)

    def _crossref(self, request: httpx.Request) -> httpx.Response:
        doi = self._doi_from(request, "/works/")
        if doi in self.broken:
            return httpx.Response(503)
        return httpx.Response(404)

    def _notices(self, request: httpx.Request) -> httpx.Response:
        doi = request.url.params["filter"].split(":", 1)[1].lower()
        items = []
        if doi in self.retracted:
            items = [{"DOI": f"10.9/retraction-of-{doi.replace('/', '-')}", "update-to": [
                {"DOI": doi, "type": "retraction"}]}]
        return httpx.Response(200, json={"status": "ok", "message": {"total-results": len(items), "items": items}})

    async def _claude(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        name = body["tools"][0]["name"]
        kind = "extract" if name == "record_structure" else "grade"
        await self._track(kind)
        try:
            if self.claude_status:
                return httpx.Response(self.claude_status)
            if kind == "extract":
                answers = self.extract_answers
                a = answers.pop(0) if len(answers) > 1 else answers[0]
            else:
                src = re.search(r"<source>\n(.*)\n</source>", body["messages"][0]["content"], re.S).group(1)
                a = {"verdict": "supported", "quote": src, "reason": "The source says so."}
            return httpx.Response(200, json={
                "stop_reason": "tool_use",
                "content": [{"type": "tool_use", "id": "t", "name": name, "input": a}],
                "usage": {"input_tokens": 10, "output_tokens": 5},
            })
        finally:
            self._done(kind)

    # -- wiring --------------------------------------------------------------
    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handle), timeout=15.0)

    def claude(self, store: Store) -> ClaudeClient:
        return ClaudeClient(self.client(), "sk-ant-secret-key-xyz", SpendMeter(store, 100.0))
