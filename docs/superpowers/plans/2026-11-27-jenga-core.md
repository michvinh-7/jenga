# Topple Core Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the graph contract, the stability engine (Python reference + TypeScript port, parity-tested), override replay, and the Markdown report that every other Topple lane builds against.

**Architecture:** `core/topple_core/` is a dependency-light, network-free Python package: `schema.py` (pydantic models + validation), `overrides.py` (replay user/Claude edits), `stability.py` (weakest-link scoring), `report.py`. `core-ts/` mirrors schema types, overrides and stability for the browser. Shared fixture towers in `fixtures/towers/` carry expected results; both languages must match them, which is the parity guarantee.

**Tech Stack:** Python 3.12, pydantic 2, pytest; Node 20, TypeScript 5, vitest, ajv.

**Spec:** `docs/superpowers/specs/2026-11-27-jenga-design.md` (§5 stability model, §6 graph shape, §7 parity, §10 acceptance)

**Later plans (one per lane, written next):** ingest, sources, tower (incl. deployment and "Ask Claude to adjust"), Skill. All consume this plan's Interfaces blocks.

## Global Constraints

- Citation health: ok 1.0 · corrected 0.7 · concern 0.5 · retracted 0.0 · not_found 0.0 · unresolved = unscored.
- Support grades: supported 1.0 · partly 0.6 · contradicted 0.0 · cant_verify excluded (except see damaged-source rule).
- Context dent: `s = central_min × (1 − 0.4 × (1 − context_avg))`.
- States: Stable ≥ 0.75 · Wobbling 0.40–0.75 · Fallen < 0.40 · plus unscored, floating, unresolved, excluded.
- Own-data claims score 1.0. Pulled blocks score 0.0.
- Constants live in one place per language (`constants.py`, `constants.ts`) and are named `CONTEXT_DENT`, `STABLE_MIN`, `WOBBLE_MIN`, `HEALTH`, `GRADE`.
- `topple_core` and `core-ts` make no network calls and import no HTTP library.
- Pull/restore recompute in the browser < 200 ms on a 60-reference paper.
- Python and TypeScript results agree on every fixture to within 1e-9.
- `state_for` / `stateFor` compare `round(score, 9)` against thresholds, so floating-point noise never flips a boundary score.

## Review Focus

1. **Extraction produces a malformed graph** (edge to a missing node id, edge pointing down a layer, cycle) → `validate_graph` raises `GraphError` naming the offending edge; scoring never loops or crashes. Test in Task 1.
2. **Duplicate edges** (same from/to twice) → validation error; `add_edge` onto an existing pair replaces it. Tests in Tasks 1 and 3.
3. **Bad pin** (score outside 0–1, or empty reason) → `OverrideError`, graph unchanged. Test in Task 3.
4. **Scores exactly on a threshold** (0.75, 0.40) → Stable and Wobbling respectively, identically in both languages. Test in Tasks 2 and 4.
5. **A paper with no conclusions or no edges at all** → empty/unscored results and a report that says so, no exception. Tests in Tasks 2 and 5.

---

## File Structure

```
core/pyproject.toml
core/topple_core/__init__.py
core/topple_core/constants.py
core/topple_core/schema.py        # models, validate_graph, load_graph, export_json_schema
core/topple_core/overrides.py     # apply_overrides
core/topple_core/stability.py     # compute_stability
core/topple_core/report.py        # render_markdown
core/tests/test_schema.py
core/tests/test_stability.py
core/tests/test_overrides.py
core/tests/test_report.py
contract/graph.schema.json       # generated from schema.py, checked in
fixtures/towers/*.json           # graph + "expected"
core-ts/package.json, tsconfig.json
core-ts/src/{types,constants,overrides,stability,index}.ts
core-ts/test/{parity,perf}.test.ts
.github/workflows/core.yml
```

---

### Task 1: Graph schema, validation and contract file

**Files:**
- Create: `core/pyproject.toml`, `core/topple_core/{__init__,constants,schema}.py`, `contract/graph.schema.json`
- Test: `core/tests/test_schema.py`

**Interfaces:**
- Produces (Python, `topple_core.schema`):
  - `Layer = Literal["citation","claim","conclusion"]`
  - `CitationStatus = Literal["ok","corrected","concern","retracted","not_found","unresolved"]`
  - `ClaimKind = Literal["cited","own_data","not_claim"]`
  - `Verdict = Literal["supported","partly","contradicted","cant_verify"]`
  - `Role = Literal["central","context"]`
  - `Node(id: str, layer: Layer, label: str|None, text: str|None, page: int|None, doi: str|None, status: CitationStatus|None, kind: ClaimKind|None = "cited" for claims, evidence: dict|None)`
  - `Edge(from_: str (alias "from"), to: str, role: Role, verdict: Verdict|None, evidence: dict|None)` — `verdict` required when the source is a citation, absent otherwise.
  - `Override(op: Literal["set_verdict","set_role","delete_edge","add_edge","reclassify","exclude","pin"], by: Literal["user","claude"], node: str|None, edge: tuple[str,str]|None, value: str|float|None, role: Role|None, verdict: Verdict|None, reason: str|None)`
  - `Graph(paper: dict, integrity: dict, nodes: list[Node], edges: list[Edge], overrides: list[Override] = [], pulled: list[str] = [], model: str|None)`
  - `class GraphError(ValueError)`
  - `validate_graph(g: Graph) -> None` — raises `GraphError`.
  - `load_graph(path: str | Path) -> Graph` — parse + validate.
  - `export_json_schema() -> dict`
- Produces: `contract/graph.schema.json` (output of `export_json_schema`, checked in).

- [ ] **Step 1: Write the failing tests**

```python
def test_mock_fixture_loads(): g = load_graph(FIX / "mock_tower.json"); assert {n.id for n in g.nodes} >= {"ref2","ref3","claimB","claimC","con1","con2"}
def test_edge_to_missing_node(): with pytest.raises(GraphError, match="claimZ"): validate_graph(graph_with_edge("ref2","claimZ"))
def test_edge_pointing_down(): with pytest.raises(GraphError, match="con1->ref2"): validate_graph(graph_with_edge("con1","ref2"))
def test_claim_to_claim_edge_rejected(): with pytest.raises(GraphError): validate_graph(graph_with_edge("claimB","claimC"))
def test_duplicate_edge(): with pytest.raises(GraphError, match="duplicate"): validate_graph(graph_with_dup("ref2","claimB"))
def test_citation_edge_requires_verdict(): with pytest.raises(GraphError, match="verdict"): validate_graph(graph_with_edge("ref2","claimB", verdict=None))
def test_contract_file_current(): assert json.loads(Path("contract/graph.schema.json").read_text()) == export_json_schema()
```

Allowed edges: citation→claim and claim→conclusion only (this also rules out cycles). `graph_with_*` are test helpers built from the mock fixture.

- [ ] **Step 2: Create `fixtures/towers/mock_tower.json`** (graph only, `expected` added in Task 2): citations `ref2` (ok), `ref3` (retracted); claims `claimB`, `claimC` (cited); conclusions `con1`, `con2`. Edges: ref2→claimB central supported; ref3→claimB context supported; ref3→claimC central supported; claimB→con1 central; claimC→con2 central.
- [ ] **Step 3: Run `cd core && pytest tests/test_schema.py -v`** → FAIL (module missing).
- [ ] **Step 4: Implement `schema.py`** with pydantic v2 (`populate_by_name`, `from` alias); `validate_graph` checks ids exist, layer direction, duplicates, citation-edge verdicts, unique node ids. Write `contract/graph.schema.json` with a `python -m topple_core.schema > contract/graph.schema.json` entry point.
- [ ] **Step 5: Run `pytest tests/test_schema.py -v`** → PASS.
- [ ] **Step 6: Commit** `feat(core): graph schema, validation and contract`

---

### Task 2: Stability engine (Python reference)

**Files:**
- Create: `core/topple_core/stability.py`, constants in `core/topple_core/constants.py`
- Create fixtures: `fixtures/towers/{mock_tower,cant_verify_damaged,unresolved,all_central_excluded,own_data,context_only,floating,thresholds,empty}.json`
- Test: `core/tests/test_stability.py`

**Interfaces:**
- Consumes: `Graph`, `Node`, `Edge` from Task 1. Calls `apply_overrides` from Task 3 — until Task 3 lands, `compute_stability` uses `g.overrides == []` only (Task 3 wires it in).
- Produces:
  - `State = Literal["stable","wobbling","fallen","unscored","floating","unresolved","excluded"]`
  - `BlockResult(score: float|None, state: State)` (frozen dataclass)
  - `compute_stability(g: Graph) -> dict[str, BlockResult]`
  - `state_for(score: float) -> State`
- Fixture format: `{"graph": {...}, "expected": {node_id: {"score": float|null, "state": State}}}`.

Algorithm (the part the spec leaves subtle; implement exactly):

```
score(citation)  = 0.0 if pulled else HEALTH[status]        # unresolved → None
score(claim own_data) = 0.0 if pulled else 1.0
score(claim not_claim) = None (state "excluded")
for claims (cited) then conclusions, n:
    if pulled(n): 0.0
    in_edges = edges into n
    if n is a cited claim and no in_edges: None, "floating"
    central, context = [], []
    for e in in_edges:
        s_src = score(src); if s_src is None: skip
        if src is citation:
            if e.verdict == "cant_verify":
                if HEALTH[src.status] == 1.0: skip
                grade = 1.0                                    # damaged source always counts
            else: grade = GRADE[e.verdict]
        else: grade = 1.0
        append grade * s_src to central or context by e.role
    had_central = any(e.role == "central" for e in in_edges)
    if had_central and not central: None, "unscored"
    elif not had_central: context_avg if context else None("unscored")
    else: min(central) * (1 - CONTEXT_DENT * (1 - mean(context) if context else 0))
pins (Task 3) replace a block's score before blocks above it are computed.
state_for: >= STABLE_MIN stable; >= WOBBLE_MIN wobbling; else fallen.
citation with unresolved → state "unresolved"; excluded overrides → "excluded".
```

- [ ] **Step 1: Write the failing tests** — one parametrized test over every fixture:

```python
@pytest.mark.parametrize("path", sorted(FIX.glob("*.json")), ids=lambda p: p.stem)
def test_fixture(path):
    data = json.loads(path.read_text()); res = compute_stability(Graph.model_validate(data["graph"]))
    for nid, exp in data["expected"].items():
        assert res[nid].state == exp["state"]
        assert res[nid].score == pytest.approx(exp["score"], abs=1e-9) if exp["score"] is not None else res[nid].score is None
def test_threshold_boundaries(): assert state_for(0.75) == "stable" and state_for(0.40) == "wobbling" and state_for(0.3999) == "fallen"
```

- [ ] **Step 2: Write fixture `expected` blocks** (hand-computed, these are the spec's values):
  - `mock_tower`: ref2 1.0 stable · ref3 0.0 fallen · claimB 0.6 wobbling · claimC 0.0 fallen · con1 0.6 wobbling · con2 0.0 fallen.
  - `cant_verify_damaged`: ref (not_found) →claim central cant_verify → claim 0.0 fallen; ref (ok) cant_verify only → claim null unscored.
  - `unresolved`: unresolved citation null unresolved; claim with only that central edge null unscored.
  - `all_central_excluded`: claim with central cant_verify on ok ref + context retracted ref → null unscored (not 0).
  - `own_data`: own_data claim 1.0; conclusion central on own_data + central on claim from retracted ref → 0.0 fallen.
  - `context_only`: claim with two context edges, grades 1.0 and 0.6 on ok refs → 0.8 stable.
  - `floating`: cited claim with no edges → null floating; conclusion resting only on it → null unscored.
  - `thresholds`:
    - claimT1: central corrected ref supported, context ok supported → 0.7 wobbling.
    - claimT2: central ok partly (0.6), context corrected supported (0.7) → 0.6×(1−0.4×0.3) = 0.528 wobbling.
    - claimT3 (exactly 0.75): central ok supported; four context edges = ok supported (1.0), concern supported (0.5), ok contradicted (0.0), retracted supported (0.0) → avg 0.375 → 0.75 stable.
    - claimT4 (exactly 0.40): central concern supported (0.5), context concern supported (0.5) → 0.5×0.8 = 0.40 wobbling.
  - `empty`: no nodes → expected `{}`.
- [ ] **Step 3: Run `pytest tests/test_stability.py -v`** → FAIL.
- [ ] **Step 4: Implement `compute_stability`** per the algorithm, evaluating layer by layer (citations, claims, conclusions).
- [ ] **Step 5: Run `pytest -v`** → all PASS.
- [ ] **Step 6: Commit** `feat(core): weakest-link stability engine with fixture towers`

---

### Task 3: Override replay

**Files:**
- Create: `core/topple_core/overrides.py`; Modify: `core/topple_core/stability.py` (call `apply_overrides` first, apply pins during scoring)
- Create fixture: `fixtures/towers/overrides.json`
- Test: `core/tests/test_overrides.py`

**Interfaces:**
- Consumes: `Graph`, `Override`, `validate_graph` (Task 1).
- Produces:
  - `class OverrideError(ValueError)`
  - `apply_overrides(g: Graph) -> tuple[Graph, dict[str, float]]` — returns a new graph with structural ops applied in order (`set_verdict`, `set_role`, `delete_edge`, `add_edge` (replaces an existing pair), `reclassify` (`value` ∈ ClaimKind), `exclude`) and a `pins` map `{node_id: score}`. Input graph is not mutated. Result is re-validated.
  - `compute_stability` now: `g2, pins = apply_overrides(g)`; excluded nodes → `None, "excluded"`; pinned node score = pin value, state via `state_for`.

- [ ] **Step 1: Write the failing tests**

```python
def test_set_verdict_contradicted(): r = score_with(mock, [set_verdict(("ref2","claimB"),"contradicted")]); assert r["claimB"].state == "fallen" and r["con1"].state == "fallen"
def test_pin_propagates(): r = score_with(mock, [pin("ref3", 1.0, "notice was for a different paper")]); assert r["claimC"].score == 1.0 and r["con2"].state == "stable"
def test_pin_out_of_range(): with pytest.raises(OverrideError): apply_overrides(with_ops(mock, [pin("ref3", 1.2, "x")]))
def test_pin_needs_reason(): with pytest.raises(OverrideError): apply_overrides(with_ops(mock, [pin("ref3", 0.5, "")]))
def test_flip_role_to_context(): r = score_with(mock, [set_role(("ref3","claimC"),"context")]); assert r["claimC"].score == pytest.approx(0.0)  # context-only, avg 0
def test_delete_edge_makes_floating(): r = score_with(mock, [delete_edge(("ref3","claimC"))]); assert r["claimC"].state == "floating"
def test_add_edge_replaces_existing(): g,_ = apply_overrides(with_ops(mock,[add_edge("ref2","claimB","context","partly")])); assert len([e for e in g.edges if (e.from_,e.to)==("ref2","claimB")]) == 1
def test_reclassify_own_data(): r = score_with(mock, [reclassify("claimC","own_data")]); assert r["claimC"].score == 1.0
def test_exclude(): r = score_with(mock, [exclude("claimB")]); assert r["claimB"].state == "excluded" and r["con1"].state == "unscored"
def test_input_not_mutated(): ...
def test_op_on_missing_edge_raises(): ...
```

`overrides.json` fixture: mock tower + `[set_verdict(ref2→claimB, partly), pin(ref3, 0.5, "…")]` with hand-computed expected (claimB = 0.6×(1−0.4×0.5)=0.48 wobbling; claimC 0.5 wobbling; con1 0.48; con2 0.5).

- [ ] **Step 2: Run `pytest tests/test_overrides.py -v`** → FAIL.
- [ ] **Step 3: Implement `apply_overrides`** and wire into `compute_stability`.
- [ ] **Step 4: Run `pytest -v`** → all PASS (incl. `overrides.json` via Task 2's parametrized test).
- [ ] **Step 5: Commit** `feat(core): replay user and Claude overrides`

---

### Task 4: TypeScript port with parity and speed tests

**Files:**
- Create: `core-ts/package.json` (name `@topple/core`, vitest, ajv), `core-ts/tsconfig.json`, `core-ts/src/{types,constants,overrides,stability,index}.ts`
- Test: `core-ts/test/parity.test.ts`, `core-ts/test/perf.test.ts`
- Create: `.github/workflows/core.yml` (runs `pytest` in `core/` and `npm test` in `core-ts/`; also fails if `contract/graph.schema.json` is stale)

**Interfaces:**
- Consumes: `contract/graph.schema.json`, `fixtures/towers/*.json`, algorithm from Tasks 2–3.
- Produces (`@topple/core`), used by the tower lane and the Skill's `tower.html`:
  - types `Graph`, `GraphNode`, `Edge`, `Override`, `State`, `BlockResult = { score: number | null; state: State }`
  - `computeStability(g: Graph): Record<string, BlockResult>`
  - `applyOverrides(g: Graph): { graph: Graph; pins: Record<string, number> }` (throws `OverrideError`)
  - `stateFor(score: number): State`
  - `pull(g: Graph, id: string): Graph`, `restore(g: Graph, id: string): Graph` (pure, toggle `pulled`)

- [ ] **Step 1: Write the failing tests**

```ts
for (const f of fixtureFiles) test(f, () => {
  const { graph, expected } = load(f);
  expect(ajv.validate(schema, graph)).toBe(true);
  const r = computeStability(graph);
  for (const [id, e] of Object.entries(expected)) {
    expect(r[id].state).toBe(e.state);
    e.score === null ? expect(r[id].score).toBeNull() : expect(r[id].score!).toBeCloseTo(e.score, 9);
  }
});
test("thresholds", () => { expect(stateFor(0.75)).toBe("stable"); expect(stateFor(0.4)).toBe("wobbling"); });
test("pull then restore round-trips", () => { /* mock: pull ref2 → claimB fallen; restore → 0.6 */ });
test("60-ref recompute under 50ms", () => { /* generated graph: 60 citations, 120 claims, 10 conclusions; time 10 pull+compute cycles; each < 50 ms */ });
```

- [ ] **Step 2: Run `cd core-ts && npm test`** → FAIL.
- [ ] **Step 3: Implement** `types.ts` (hand-written to match the contract; ajv test guards drift), `constants.ts`, `overrides.ts`, `stability.ts` as straight ports of the Python modules.
- [ ] **Step 4: Run `npm test`** → all PASS; run `pytest` in `core/` → still PASS.
- [ ] **Step 5: Commit** `feat(core-ts): browser stability engine with parity CI`

---

### Task 5: Markdown stability report

**Files:**
- Create: `core/topple_core/report.py`; Modify: `core/topple_core/stability.py`, `core-ts/src/stability.ts`
- Test: `core/tests/test_report.py`, `core-ts/test/parity.test.ts`

**Interfaces:**
- Consumes: `Graph`, `compute_stability`, `apply_overrides`.
- Produces: `render_markdown(g: Graph) -> str` — used by the API's `GET /report?format=md` and the Skill's `report.md`. (PDF rendering belongs to the tower lane.)

Report order (spec §7 reply order): title + DOI; integrity warning if `integrity.status != "clean"`; "Fallen conclusions" (each with the sources that sank it: the citation(s) whose edge supplied `central_min`, with verdict and quote or notice URL); "Wobbling conclusions"; "Unscored"; "Overrides" (each op, `by`, reason); footer line "Scores test the paper's sources, not its own experiments. Graded with {model}."

- [ ] **Step 1: Write the failing tests**

```python
def test_mock_report():
    md = render_markdown(load_graph(FIX/"mock_tower.json"))
    assert md.index("## Fallen conclusions") < md.index("## Wobbling conclusions")
    assert "con2" in section(md, "Fallen conclusions") and "ref3" in section(md, "Fallen conclusions")
    assert "con1" in section(md, "Wobbling conclusions")
def test_overrides_listed(): md = render_markdown(load_graph(FIX/"overrides.json")); assert "pin" in section(md,"Overrides") and "by user" in section(md,"Overrides")
def test_integrity_warning(): ...  # integrity.status = "hidden_text" → warning line before Fallen section
def test_empty_paper(): assert "No conclusions were found" in render_markdown(load_graph(FIX/"empty.json"))
def test_footer(): assert "not its own experiments" in render_markdown(load_graph(FIX/"mock_tower.json"))
```

Add a `sinking_sources(g, results, node_id) -> list[str]` helper in `stability.py` (walks down central edges whose strength equals the block's `central_min`); export it for the tower lane's cards.

Port it as `sinkingSources(g: Graph, results: Record<string, BlockResult>, id: string): string[]` in `core-ts/src/stability.ts`, with a vitest case: mock tower, `sinkingSources(…, "con2")` → `["ref3"]`, and the same assertion in Python.

- [ ] **Step 2: Run `pytest tests/test_report.py -v` and `cd core-ts && npm test`** → FAIL.
- [ ] **Step 3: Implement `render_markdown`, `sinking_sources` and `sinkingSources`.**
- [ ] **Step 4: Run `pytest -v` and `npm test`** → all PASS.
- [ ] **Step 5: Commit** `feat(core): markdown stability report`
