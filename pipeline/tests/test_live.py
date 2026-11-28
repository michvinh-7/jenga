"""Smoke test against a deployed pipeline. Runs only with JENGA_LIVE=1 and JENGA_API_URL set:

    JENGA_LIVE=1 JENGA_API_URL=https://<render-host> pytest -m live tests/test_live.py

It spends real Claude money (one small paper) and uses the real registries.
"""

import json
import os
import time

import httpx
import pytest
from jenga_core.schema import parse_graph

API = os.environ.get("JENGA_API_URL", "").rstrip("/")
pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("JENGA_LIVE") != "1" or not API, reason="set JENGA_LIVE=1 and JENGA_API_URL"),
]

# "Attention Is All You Need" (arXiv:1706.03762): a short, openly licensed paper whose DOI resolves to a
# directly downloadable PDF and which cites registered works. The DOI is the arXiv-issued one.
DOI = "10.48550/arXiv.1706.03762"
DEADLINE_S = 180


def test_healthz():
    r = httpx.get(f"{API}/healthz", timeout=30)
    assert r.status_code == 200 and r.json() == {"ok": True}


def test_doi_run_produces_a_graph():
    with httpx.Client(base_url=API, timeout=30) as c:
        r = c.post("/papers", json={"doi": DOI})
        assert r.status_code in (200, 201, 202), r.text
        pid = r.json()["id"]

        deadline = time.monotonic() + DEADLINE_S
        graph = None
        with httpx.Client(base_url=API, timeout=httpx.Timeout(30, read=DEADLINE_S)) as s:
            with s.stream("GET", f"/papers/{pid}/events") as stream:
                assert stream.status_code == 200
                for line in stream.iter_lines():
                    assert time.monotonic() < deadline, f"no graph event within {DEADLINE_S}s"
                    if not line.startswith("data:"):
                        continue
                    event = json.loads(line[5:])
                    if event["type"] == "error":
                        pytest.fail(f"pipeline error at {event.get('stage')}: {event['message']}")
                    if event["type"] == "graph":
                        graph = parse_graph(event["graph"])
                        break
        assert graph is not None, "stream ended without a graph event"
        citations = [n for n in graph.nodes if n.layer == "citation"]
        assert any(n.status == "ok" for n in citations), [n.status for n in citations]
