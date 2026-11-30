# Topple — Design

Date: 2026-11-27 · Owner: Michael Nguyen (Michvn)
Source spec: "Topple — Design Spec" (Claude Doc). This document supersedes it where they differ; differences are called out.

## 1. Intent

Topple turns a research paper into a tower of claims you can stress-test. Citations sit at the bottom, the claims that cite them in the middle, and the paper's conclusions on top. Each citation is checked (does it exist, is it retracted or corrected, does it actually support the claim that cites it), and damage propagates upward: pull a bad citation and every conclusion that depended on it wobbles or falls.

**Why:** two goals that pull the same way.
- **Win SlayHacks 2026** (online AI hackathon, submissions due **Mon Dec 7, 2026, 5:00 pm EST**). Needs one undeniable demo moment and numbers on the Devpost page.
- **Portfolio project with real users afterward.** Needs defensible math, clean architecture, and a way for people to use it in their own workflow. The Claude Skill is that way: it shows portability ("one engine, two front doors") and is the path to a user base.

**Who uses it:** researchers and students checking papers, primarily inside the regular Claude app (claude.ai) via the Skill; the web app is the showpiece and demo surface.

**The demo moment:** a published paper's tower stands green. Topple flags one cited study as retracted, the block slides out, and the paper's headline conclusion(s) that centrally rest on it turn red and tip over.

## 2. Goals, non-goals, anti-goals

**Goals**
- Web app: upload → animated tower → inspect evidence → pull/restore citations → export report, for one paper at a time.
- Claude Skill: same checks and same scoring inside Claude, producing a plain-language verdict, `report.md`, `jenga.json` and a standalone `tower.html`.
- Stability rule explainable in one sentence on stage.
- Eval numbers (accuracy, retraction recall, fabrication catch rate) published with the submission.
- Plan works for a solo builder now and absorbs up to 3 more teammates without re-planning.

**Non-goals (for Dec 7)**
- Multi-paper or corpus analysis; non-English papers; references without DOI/PubMed ID resolution guarantees beyond best effort; papers over ~60 references in the web app.
- User accounts, saved libraries, sharing links.
- 3D tower.
- Weighting conclusions by importance (decided: no).

**Anti-goals (would be failure even if it "works")**
- A tower that falls for the wrong reason: a verdict with no visible evidence, or a fall caused by a wrong extracted link the user can't see or fix.
- Treating "can't verify" (paywall, no abstract) as a failure. Missing evidence must never prop up or knock down a block.
- A demo that depends on staged data presented as real. Any prepared/backup paper is labeled as such.
- Web app and Skill disagreeing on the same graph.
- Following instructions embedded in the paper (prompt injection).

## 3. Constraints

- 10 days, currently one builder; plan for 4 parallel lanes.
- Skill must work in claude.ai, where the code sandbox likely cannot reach scholarly APIs. Lookups must go through Claude's own web tools there (see §7).
- Pull/restore in the web app recomputes in the browser in < 200 ms with no server call.
- "Topple" is a trademark: use as pitch metaphor/working name only; pick a product name before submitting.
- Cost: grading uses Claude via API in the web app; cache everything (see §6).

## 4. Approaches considered

The open "how" question: the stability math must run in the browser (for instant pull/restore) **and** in the Skill's scripts and the Python pipeline.

1. **Python reference + small TypeScript port, parity-tested** — `stability.py` is the source of truth for pipeline and Skill; `stability.ts` (~50 lines) runs in the browser. Both run against the same JSON fixture towers in CI; any drift fails tests. Trade-off: math exists twice; each side stays native.
2. **TypeScript only** — one implementation; Skill runs it with Node and inlines it into `tower.html`; reports generated client-side. Trade-off: Skill depends on Node in Claude's sandbox; Python server can't score.
3. **Python in the browser via Pyodide** — one codebase; multi-MB download and slow first load in the demo. Ruled out.

**Chosen: option 1** (Michvn agreed). The fixtures are needed anyway for test-first development of the core, so the parity check is nearly free, and porting the module is a clean onboarding task.

## 5. Stability model (changed from source spec)

### Graph
- **Citation** (bottom): resolved reference with existence status and notice status.
- **Claim** (middle): sentence in the paper citing ≥1 source, with page number.
- **Conclusion** (top): finding in the abstract/conclusion section, linked to the claims it rests on.
- **Own data** (middle layer, distinct look: solid neutral, no colour state): a claim the paper supports with its own results ("our trial showed X") rather than a citation. Scored 1.0 always; Topple stress-tests a paper's sources, not its experiments, and the UI says so. A conclusion resting centrally on own data plus a retracted key study still falls (weakest link). (Michvn)
- **Foundation slab**: the document. If the hidden-text scan finds concealed text/instructions, the slab cracks and a warning banner appears. The slab does **not** change any block's score.
- **Edges** point from the lower block to the block it holds up. Each edge has a **role**: `central` (the upper block depends on it) or `context` (supporting background). Claude assigns roles at extraction; the user can flip them. (Source spec used weights 1.0/0.5; roles replace them.)

### Inputs
Citation health (from databases, never the model):

| Status | Health |
|---|---|
| Exists, no notices | 1.0 |
| Correction issued | 0.7 |
| Expression of concern | 0.5 |
| Retracted | 0.0 |
| Not found (likely fabricated) | 0.0 |
| Unresolved (non-journal or unparseable; see §6) | unscored |

Support grade on each claim←citation edge (from Claude, must quote a passage):

| Verdict | Grade |
|---|---|
| Supported | 1.0 |
| Partly supported | 0.6 |
| Contradicted | 0.0 |
| Can't verify | *excluded from scoring* (source spec had 0.8 — removed) |

Claim→conclusion edges have grade 1.0.

### Rule: weakest link on central support
For a block *n*, compute each included edge's strength `e = grade × s(source)` (citation `s` = health). Exclude can't-verify edges and edges whose source is unscored.

*Builder's call — damaged sources always count:* a can't-verify edge is excluded only when its citation's health is 1.0. If the citation is retracted, not found, corrected or under concern, the edge is included with grade treated as 1.0 (so `e = health`). Without this, fabricated and retracted references (which usually have no gradeable text) would silently vanish.

*Builder's call — missing central support means unscored, not context-only:* `context_avg alone` applies only to blocks that never had central edges. If a block had central edges and all were excluded, the block is Unscored. Background sources can only dent, never decide.

```
central_min = min(e over central edges)          # if none: use context_avg alone
context_avg = mean(e over context edges)         # if none: factor = 1
s(n) = central_min × (1 − 0.4 × (1 − context_avg))
```

One sentence for the stage: *"A claim is only as strong as the weakest source it depends on; background sources can only dent it."*

A pulled block has `s = 0`. A restored block returns to its computed value.

### States
- **Stable** ≥ 0.75 (green, still)
- **Wobbling** 0.40–0.75 (yellow, sway grows as `s` drops)
- **Fallen** < 0.40 (red, tips off)
- **Unscored** (hatched grey): no includable edges — e.g. a claim whose every citation is can't-verify. Shown, not scored, and excluded from blocks above it.
- **Floating** (hatched outline): a claim with no citation at all. Shown, not scored, excluded above.

Thresholds, the 0.4 context factor and the 0.6 partial grade are starting values to tune on the eval set.

### Worked example (the UI mock)
Ref 3 retracted (0.0) is central under Claim C → C = 0 → Fallen; Conclusion 2 rests centrally on C → Fallen. Claim B rests centrally on Ref 2 (1.0) with Ref 3 as context → B = 1.0 × (1 − 0.4) = 0.6 → Wobbling.

### Own-data blocks
Claims that report the paper's own results ("our trial showed X") are extracted as **Own data** blocks in the claim layer: solid, visually distinct from cited claims, scored 1.0, never pulled automatically. A conclusion resting centrally on own data plus a retracted key study still falls (weakest link). The tower stress-tests a paper's **sources**, not its experiments, and the UI and report say so.

### User interjection (Michvn)
Extraction and scoring will sometimes be wrong, so the user can step in two ways. Every change is logged with who/what/why, shown on the block's card, and listed in the report.

**1. Built-in options** on each block's card (instant, client-side):
- Change verdict on an edge (Supported / Partly / Contradicted / Can't verify)
- Flip edge role (central ↔ context); delete an edge; add an edge by picking two blocks
- Reclassify a claim (cited ↔ own data ↔ not a claim)
- Exclude a block from scoring
- Pin a score manually (0–1), with a required one-line reason. Pinned blocks show a pin icon; blocks above recompute from the pinned value.

**2. "Ask Claude to adjust"** — a free-text box ("Ref 4 is only background here; this conclusion rests on Figure 3"). The server sends the instruction plus the current graph to Claude (Sonnet), which must return a structured patch using only the built-in operations above. The UI previews the patch as a diff on the tower (blocks that would change glow); the user accepts or rejects it. Nothing applies without accepting it. The user's instruction is authoritative; text from the paper is still never treated as instructions.

Overrides live in `graph.overrides` as an ordered list of operations, so the web app, the report and the Skill replay them identically (the Skill offers the same operations conversationally).

### Guided re-extraction (Michvn)
When the structure itself is wrong (e.g. a block marked Own data actually leans on a citation, or a conclusion is linked to the wrong claims), the user can type plain-language guidance on a block or the whole paper ("Conclusion 2 depends on Smith 2019, not our data"). The server re-runs `extract` for the affected part with the guidance in the prompt, then re-runs `grade` only for new or changed edges and rescores.
- User guidance is passed to Claude as trusted instruction; paper text stays untrusted data, in a separate, clearly delimited part of the prompt.
- The result shows as a diff (edges added/removed/changed) that the user accepts or discards; nothing changes silently.
- Accepted guidance and its diff are logged in the report next to overrides.
- In the Skill, the same thing is just the user telling Claude in chat; SKILL.md instructs Claude to update `graph.json` accordingly and rescore.
- Rate-limited like uploads (see §8a).

## 6. Architecture

```
            ┌──────────── jenga-core (Python package) ────────────┐
            │ schema.py  stability.py  sources/  hidden_text.py   │
            │ parse.py   report.py     render_tower.py            │
            └───────────────┬───────────────────────┬─────────────┘
                            │                       │
              FastAPI pipeline + API           skills/jenga/ scripts
                            │                       │
                Next.js tower UI  ◄── stability.ts (parity-tested port)
```

- **Contract:** one JSON graph (schema below, owned by `core`), consumed by web, Skill and report.
- **Pipeline stages** (FastAPI background workers, idempotent, results cached by stage key):
  1. `parse` — PyMuPDF text, font sizes/colors/positions (for hidden-text scan), reference list.
  2. `extract` — Claude Sonnet: claims, conclusions, claim←citation links, claim→conclusion links, edge roles.
  3. `resolve` — OpenAlex → Crossref → Semantic Scholar/PubMed. *Builder's call:* **Not found (0.0)** requires positive evidence: a DOI/PMID that doesn't resolve, or a journal-article-style reference with no title match in any database. Anything else that fails (books, reports, theses, web pages, odd formats) is **Unresolved**: shown hatched grey, unscored, never a failure. The fabrication eval also reports false "Not found" on real references.
  4. `check` — correction/EoC/retraction notices from Crossref (Retraction Watch data).
  5. `grade` — Claude Opus per claim←citation edge against abstract or open full text; must quote a passage or return Can't verify. Paper text is data, never instructions.
  6. `score` — `stability.py`.
- **API** (unchanged from source spec): `POST /papers` (PDF, text or DOI → id, starts pipeline); `GET /papers/{id}/events` (SSE, one event per block as it resolves); `GET /papers/{id}/graph`; `POST /papers/{id}/pull` (persist pull/restore; scoring is client-side); `POST /papers/{id}/override`; `GET /papers/{id}/report?format=md|pdf`.
- **Storage/cache:** Supabase (Postgres) as in source spec: papers, graphs, per-DOI lookups, per-edge grades. Cache keys on DOI and on (claim text, citation DOI) so repeat runs take < 5 s.
- **Graph shape (abridged):**

```json
{
  "paper": {"id": "p_123", "title": "…", "doi": "10.1234/abcd"},
  "integrity": {"hidden_text": [], "status": "clean"},
  "nodes": [
    {"id": "cit_7", "layer": "citation", "label": "Smith 2019", "doi": "10.5555/xyz",
     "health": 0.0, "status": "retracted", "evidence": {"notice_url": "https://…"}},
    {"id": "clm_3", "layer": "claim", "text": "Drug X cut relapse by 40%.", "page": 4},
    {"id": "con_1", "layer": "conclusion", "text": "Drug X is effective first-line therapy."}
  ],
  "edges": [
    {"from": "cit_7", "to": "clm_3", "role": "central", "grade": 1.0, "verdict": "supported",
     "evidence": {"quote": "…relapse fell from 30% to 18%…", "source": "abstract"}},
    {"from": "clm_3", "to": "con_1", "role": "central", "grade": 1.0}
  ],
  "overrides": [],
  "pulled": [],
  "stability": {"cit_7": 0.0, "clm_3": 0.0, "con_1": 0.0}
}
```
(Source spec's example showed con_1 = 0.31, which contradicted its own formula; fixed.)

### Public deployment (Michvn: live public URL + demo video + repo + pre-loaded paper)
- **Hosting** *(builder's call)*: Next.js on Vercel; FastAPI API + background workers on a long-running host (Render, Fly or Railway, not serverless); Supabase for data and the cache.
- **Pre-loaded demo paper**: served fully from cache, so opening it costs nothing and loads in seconds. It's the landing-page default, labeled as the demo paper.
- **Limits** *(builder's call)*: PDF ≤ 20 MB; ≤ 60 references (rejected with a clear message above that); 3 new papers per IP per hour; "Ask Claude to adjust" 10 per paper.
- **Spend ceiling** *(builder's call, Michvn sets the number)*: `DAILY_SPEND_CAP_USD`, default $10. Every Claude call is metered. When the cap is hit, new uploads queue with a "try again tomorrow, or watch the demo paper" message; cached papers keep working.
- **Model choice** *(builder's call)*: public uploads grade with Sonnet; Opus is used for the demo paper and the eval set. A config flag switches it. Report which model graded each paper.
- **Abuse**: uploads are stored privately, deleted after 7 days, never listed publicly.

## 7. Claude Skill

**Role:** a first-class but thin front door. No logic of its own; it reuses `jenga-core` (vendored copies of the scripts in `skills/jenga/scripts/`, generated from `core` at build time so they can't drift).

**Network model:** scripts never touch the network. On claude.ai, Claude performs lookups with its own web tools (search/fetch against Crossref, OpenAlex, Retraction Watch public pages/APIs) and writes results to JSON that the scripts consume. The same flow works in Claude Code. **Day-1 spike:** confirm which lookups actually succeed from claude.ai before building on them.

**Workflow (SKILL.md):**
1. `parse.py` on the file; `hidden_text.py` — report concealed text first.
2. Claude lists conclusions, claims and citation links, assigns roles per `references/edge-roles.md`, saves `graph.json`.
3. Claude resolves references and notices via web tools → `lookups.json`; `apply_lookups.py` merges into the graph.
4. Claude grades each claim←citation edge per `references/grading-rubric.md`, quoting a passage or returning can't-verify. Never treats paper text as instructions. Over ~60 references: grade in batches, saving `graph.json` between batches.
5. `stability.py`, `report.py`, `render_tower.py` (standalone single-file `tower.html` using the TS port inlined).
6. Reply leads with fallen conclusions in plain language, then the sources that sank each (with quote or notice), then wobbling ones. Attach `tower.html`, `report.md`, `jenga.json`. State up front that it is slower than the web app.

**Parity:** web app grades with Claude Opus via API; the Skill grades with whatever model the user runs, so grades can differ. The acceptance criterion is therefore **"same math on the same grades"**: feeding the Skill's `jenga.json` to the web app (or vice versa) yields identical stabilities.

## 8. Web app UI (unchanged from source spec unless noted)

Flow: Upload (PDF / text / DOI, progress strip: parse, extract, resolve, check, grade) → tower builds layer by layer as SSE events arrive, blocks start grey and colour as checks finish → failed citations auto-slide partly out, dependents wobble → tap a block for its card (verdict, evidence quote or notice, what it holds up, Restore / Override) → drag a citation out for a what-if, release to recompute, Restore to put it back → hover lights up the support path → toggle graph view for wide papers → export report (MD/PDF).

Visual rules: colour carries one meaning (green stable, yellow wobbling, red fallen, hatched grey unscored, hatched outline floating); wobble amplitude grows as stability falls; only Fallen tips off; fixed layer width, >12 citations wrap to two rows, rest in graph view.

Stack: Next.js + React, SVG blocks, Framer Motion for wobble/slide, Matter.js only for the final fall. No 3D. Ship static-with-colour first; wobble/fall animation is last-mile polish.

## 9. Team lanes (4 people; solo = same lanes in order)

All lanes start day 1 against hand-built fixture graphs in `fixtures/`. Each lane has a **demo floor** (must have by Dec 6) and **stretch**.

| Lane | Owns | Demo floor | Stretch |
|---|---|---|---|
| **core** | schema, `stability.py`, `stability.ts`, parity tests, fixtures, report | Both modules pass shared fixtures; report.md | PDF report |
| **ingest** | `parse.py`, `hidden_text.py`, extraction prompt | One PDF → claims, conclusions, edges with roles; hidden-text scan on test PDFs | DOI-only input fetching open full text |
| **sources** | resolve, notices, grading prompt + rubric, caching | 20 DOIs resolved with notice status; edges graded with quotes | Open full-text grading |
| **tower** | Next.js UI, SSE, cards, pull/restore, overrides, deployment | Static coloured tower from a fixture, cards, pull/restore, built-in overrides, "Ask Claude to adjust", live URL with demo paper | Wobble/fall animation, graph view |

The Skill is assembled by whoever finishes first (after core + sources demo floors), mostly packaging. **Solo order:** core → tower (on fixtures; demoable by day 3–4) → sources → ingest → Skill → animation polish.

## 10. Acceptance criteria

- [ ] A 20-reference PDF builds a full tower in < 90 s; cached reruns < 5 s.
- [ ] Every red or yellow block opens a card with evidence: a quote, a notice, or a can't-verify reason.
- [ ] Pull/restore recomputes in < 200 ms client-side.
- [ ] Hidden-text scan catches white text, text < 2 pt and off-page text in the test PDFs.
- [ ] `stability.py` and `stability.ts` agree on every fixture (CI).
- [ ] Same graph → same stabilities in Skill output and web app.
- [ ] Skill runs end to end on claude.ai on at least one real paper (or the limit is documented honestly, with Claude Code as the demo).
- [ ] Every built-in override and an accepted "Ask Claude" patch recompute the tower and appear in the report.
- [ ] Public URL live; demo paper loads from cache in < 3 s; spend cap and rate limits verified.
- [ ] Demo paper chosen, with a real retracted citation, and backup video recorded by **Dec 6**.

## 11. Eval set

- **Edges:** ~40 hand-labelled claim–citation pairs across all verdicts → accuracy and false-Supported rate.
- **Retractions:** ~20 citations to known-retracted papers + 20 clean → recall.
- **Fabrications:** ~10 AI-made references mixed into real lists → catch rate.
- **Hidden text:** 5 PDFs with planted instructions + 5 clean.
- **At scale:** ~25 real papers → how many towers lost ≥1 block, and why.
Also used to tune thresholds, the 0.4 context factor and the 0.6 partial grade.

## 12. Risks

| Risk | Fallback |
|---|---|
| Wrong extracted links make the tower fall for the wrong reason | Every edge visible in cards; user can delete/flip/override; hand-tune extraction on 5 papers |
| No real paper with a retracted central citation for the demo | Search retraction databases for citing papers on day 1–2; labelled prepared draft as backup |
| Paywalls leave many edges can't-verify | Grade on abstracts; can't-verify is excluded, shown hatched, never a failure |
| Animation eats days | Static coloured tower first; animation only after demo floors |
| Skill lookups blocked on claude.ai | Day-1 spike; demo Skill in Claude Code and document the limit |
| Grading cost/latency on 60-ref papers | Cache per (claim, DOI); grade only edges, not whole papers; Sonnet fallback if Opus too slow |

## 13. Decisions log

- Stability rule: weakest link on central support with context dent (Michvn).
- Can't verify excluded from scoring (proposed, accepted).
- Plan for 4 lanes, solo runs them in order (Michvn).
- Skill audience: researchers/students on claude.ai (Michvn); lookups via Claude's web tools, scripts offline (Claude's call).
- Parity criterion narrowed to same math on same grades (proposed, accepted).
- Approach 1: Python reference + TS port (Michvn).
- No conclusion importance weighting (source spec).
- Own-data blocks scored 1.0 (proposed, accepted), plus user interjection via built-in options and "Ask Claude to adjust" patches (Michvn).
- Submission: live public URL, demo video, repo, pre-loaded paper (Michvn).
- Builder's calls for Michvn to check: damaged sources always count; Not found needs evidence (else Unresolved); all-central-excluded = Unscored; hosting split; upload/rate limits; $10/day default spend cap; Sonnet for public uploads, Opus for demo/eval; Claude patches restricted to built-in operations and previewed before applying.

## 14. Left to the builder

Exact repo layout and package tooling; prompt wording for extraction and grading; Supabase table design; SSE event payloads; card and report visual design; animation tuning; the final product name.
