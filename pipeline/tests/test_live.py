"""Smoke test against a deployed pipeline. Runs only with TOPPLE_LIVE=1 and TOPPLE_API_URL set:

    TOPPLE_LIVE=1 TOPPLE_API_URL=https://<render-host> pytest -m live -s tests/test_live.py

It spends a little real Claude money and uses the real registries. Optional:
TOPPLE_LIVE_DOI (paper to check) and TOPPLE_LIVE_TIMEOUT (seconds to wait for the graph, default 240).
Note the public limit of 3 papers per IP per hour: each run of this file uses one.
"""

import json
import os
import time

import httpx
import pytest
from topple_core.schema import parse_graph

API = os.environ.get("TOPPLE_API_URL", "").rstrip("/")
pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("TOPPLE_LIVE") != "1" or not API, reason="set TOPPLE_LIVE=1 and TOPPLE_API_URL"),
]

# UNVERIFIED default: "Attention Is All You Need" (arXiv). Its DOI is DataCite-issued, its reference list has few
# DOIs, and whether OpenAlex serves an open-access PDF for it was never checked. Pick a recent open-access paper
# from a Crossref-DOI publisher with a modest reference list (e.g. a PLOS ONE or eLife article) and set TOPPLE_LIVE_DOI.
DOI = os.environ.get("TOPPLE_LIVE_DOI") or "10.48550/arXiv.1706.03762"
TIMEOUT_S = float(os.environ.get("TOPPLE_LIVE_TIMEOUT") or 240)
FOOTER = "Scores test the paper's sources, not its own experiments."


def detail(r: httpx.Response) -> str:
    try:
        return str(r.json().get("detail", r.text))
    except ValueError:
        return r.text


def test_healthz():
    r = httpx.get(f"{API}/healthz", timeout=30)
    assert r.status_code == 200 and r.json() == {"ok": True}


def test_doi_run_produces_a_graph_and_report():
    with httpx.Client(base_url=API, timeout=30) as c:
        r = c.post("/papers", json={"doi": DOI})
        if r.status_code == 429:
            pytest.fail("Rate limited: 3 papers per IP per hour - wait an hour, or the proxy-IP setting "
                        "TRUSTED_PROXY_HOPS is wrong (all visitors share one IP). Server said: " + detail(r))
        if r.status_code == 503:
            pytest.fail("Service busy or over budget: " + detail(r))
        assert r.status_code in (200, 201, 202), f"{r.status_code}: {detail(r)}"
        pid = r.json()["id"]

        deadline = time.monotonic() + TIMEOUT_S
        graph = None
        with c.stream("GET", f"/papers/{pid}/events", timeout=httpx.Timeout(30, read=TIMEOUT_S)) as stream:
            assert stream.status_code == 200, stream.read()
            for line in stream.iter_lines():
                assert time.monotonic() < deadline, f"no graph event within {TIMEOUT_S:.0f}s"
                if not line.startswith("data:"):
                    continue
                event = json.loads(line[5:])
                if event["type"] == "error":
                    pytest.fail(f"pipeline error at stage {event.get('stage')}: {event['message']} "
                                f"(may be the chosen paper, not the deploy; try another TOPPLE_LIVE_DOI)")
                if event["type"] == "graph":
                    graph = parse_graph(event["graph"])
                    break
        assert graph is not None, "stream ended without a graph event"

        citations = [n for n in graph.nodes if n.layer == "citation"]
        assert citations, "graph has no citation nodes"
        stored = c.get(f"/papers/{pid}/graph")
        assert stored.status_code == 200, detail(stored)
        assert parse_graph(stored.json()).model_dump() == graph.model_dump()
        report = c.get(f"/papers/{pid}/report", params={"format": "md"})
        assert report.status_code == 200 and FOOTER in report.text, detail(report)

        statuses: dict[str, int] = {}
        for n in citations:
            statuses[n.status] = statuses.get(n.status, 0) + 1
        conclusions = [n for n in graph.nodes if n.layer == "conclusion"]
        stability = graph.stability or {}
        print(f"\ncitation statuses: {statuses}")
        print(f"conclusions: {len(conclusions)}, stability: "
              f"{ {n.id: stability.get(n.id) for n in conclusions} }")
