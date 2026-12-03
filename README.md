# Topple

[![CI](https://github.com/michvinh-7/topple/actions/workflows/core.yml/badge.svg)](https://github.com/michvinh-7/topple/actions/workflows/core.yml)

**Pull a bad source. Watch what falls.**

Topple turns a research paper into a tower: its cited sources at the bottom, the claims that cite them in the middle, and the paper's conclusions on top. It checks every source (does it exist, has it been retracted or corrected, does it actually say what the claim says it does) and passes the damage upward. Pull out a weak source and you see exactly which conclusions wobble or fall.

Scores test the paper's **sources**, not its own experiments.

Built for SlayHacks 2026 (submissions due Mon 7 Dec 2026, 5:00 pm EST).

---

## How it works

```
 PDF / text / DOI
        │
   parse ──► hidden-text scan        PyMuPDF; flags white, tiny, off-page and instruction-like text
        │
   extract                           Claude reads the paper: references, cited claims, own-data claims, conclusions
        │
   resolve                           OpenAlex → Crossref → PubMed: does each reference exist?
        │
   check                             Crossref / Retraction Watch: retracted, corrected, expression of concern?
        │
   grade                             Claude grades each claim–source link; every verdict needs a verbatim quote
        │
   score                             weakest-link stability, identical in Python and the browser
        │
   tower ◄── live event stream       blocks appear as each check finishes
```

**The stability rule, in one sentence:** a claim is only as strong as the weakest source it depends on; background sources can only dent it.

- Source health comes from databases, never the model: ok 1.0 · corrected 0.7 · expression of concern 0.5 · retracted 0.0 · not found 0.0.
- "Not found" needs positive evidence (a dead DOI, or a journal article that matches nothing). Everything else that fails to resolve is *unresolved* and shown grey, never counted as a failure.
- "Can't verify" (paywalls, no abstract) is shown hatched grey and left out of the score, so missing evidence never props a block up or knocks it down.
- Paper text is treated as data, never instructions, and hidden text is flagged on the paper's foundation slab.

You can step in when the machine is wrong: change a verdict, flip a source between central and context, pin a score with a reason, reclassify a claim, or type an instruction and let **Ask Claude to adjust** propose a change you preview before accepting. Every change is logged in the report.

## Status (29 Nov 2026)

| Part | State |
|---|---|
| **Core engine** (`core/`, `core-ts/`) | ✅ Done. Graph contract, weakest-link scoring, overrides, Markdown report. Python and TypeScript parity-tested on shared fixture towers. |
| **Web tower** (`web/`) | ✅ Works end to end: tower, evidence cards, pull/restore, built-in overrides, Ask Claude to adjust, live mode, upload, wobble and fall animation. |
| **UI redesign** | 🟡 In progress, Tasks 1–3 of 9 merged (Tailwind theme, block colours and contrast, home shell and stage). Phone layout, evidence sheet, pull moment, trust page, live/error states and polish remain. |
| **Pipeline service** (`pipeline/`) | ✅ Done. Parse, hidden-text scan, extraction, lookups, retraction checks, grading, runner, API, DOI input, spend cap, rate limits, `topple` CLI. |
| **Demo paper** | ⏳ Not yet. The site still shows a six-block sample tower. |
| **Eval numbers** | ⏳ Harness built; labelled examples and the run are still to do. |
| **Deployment** | ⏳ Blueprint and settings ready (Render + Supabase for the API, Vercel for the web). Live URL coming. |
| **Claude Skill** | ⏳ Not started (planned: the same checks inside Claude, producing a standalone `tower.html`). |

Test counts on `master`: core 95 · pipeline 731 (+3 live tests skipped without a deployed API) · core-ts 45 · web 202.

### Plan to 7 December

| Days | Work |
|---|---|
| Nov 30 – Dec 3 | Finish the UI redesign (Tasks 4–9). Deploy the API and web app. |
| Dec 2 – Dec 3 | Run the real demo paper with `topple precompute`. Package the Claude Skill. |
| Dec 4 | Label the eval set and run `topple eval`; put real numbers on the trust page. |
| Dec 5 | Fixes, README, Devpost write-up. |
| Dec 6 | Feature freeze. Record the demo and a backup video. |
| Dec 7 | Submit by noon. |

If time runs short, cut in this order: Skill on claude.ai (demo it in Claude Code), PDF export, graph view, the large eval run.

## Quick start

You need Python 3.12+ and Node 22.

```sh
git clone https://github.com/michvinh-7/topple.git
cd topple

# Python: engine + pipeline
python3 -m venv .venv && source .venv/bin/activate
pip install -e core -e "pipeline[dev]"

# Node: browser engine + web app
npm ci
```

Run the demo (no API key, no backend):

```sh
npm run dev -w web          # http://localhost:3000
```

Run the full app, checking real papers. Set it up once with two env files (both git-ignored):

```sh
cp .env.example .env                  # then put your ANTHROPIC_API_KEY in it
echo "NEXT_PUBLIC_API_URL=http://localhost:8000" > web/.env.local
```

Then, each time:

```sh
topple serve                # the API (reads .env when run from the repo root)
npm run dev -w web          # the web app, in a second terminal
```

`topple doctor` checks your setup for free. Variables already set in your shell win over `.env`.

Other commands: `topple precompute` (run one paper as the demo, costs Claude credits) and `topple eval` (measure accuracy on labelled examples). Each has `--help`.

## Tests

```sh
(cd core && pytest -q)
(cd pipeline && pytest -q)
npm test -w core-ts
npm test -w web
npm run typecheck -w web
```

CI runs all of these on every push, and fails if the Python and TypeScript engines disagree or `contract/graph.schema.json` is stale. After changing the schema, regenerate it with `python -m topple_core.schema > contract/graph.schema.json` (from `core/`).

## Repo layout

| Path | What it is |
|---|---|
| `core/` | `topple_core` (Python): graph schema and validation, stability scoring, overrides, Markdown report. |
| `core-ts/` | `@topple/core`: the same engine in TypeScript, used by the browser so pulls recompute instantly. |
| `contract/` | `graph.schema.json` (generated from `core/`) and `events.md` (the pipeline's event stream). The web app and pipeline are both built against these. |
| `fixtures/towers/` | Hand-checked test towers both engines must agree on, plus `reject/` graphs both must refuse. |
| `pipeline/` | `topple_pipeline`: FastAPI service, one module per stage, the `topple` CLI, Dockerfile. See [`pipeline/README.md`](pipeline/README.md). |
| `web/` | Next.js app. See [`web/README.md`](web/README.md). |
| `eval/` | Format and instructions for the labelled eval set. See [`eval/README.md`](eval/README.md). |
| `render.yaml` | Render blueprint for the pipeline service. |
| `docs/superpowers/` | Design spec and implementation plans. |

## Deploy

- **API:** Render, from `render.yaml`, with Supabase Postgres. Environment variables and steps in [`pipeline/README.md`](pipeline/README.md).
- **Web:** Vercel with root directory `web`. Settings in [`web/README.md`](web/README.md). Without `NEXT_PUBLIC_API_URL` the site runs in demo-only mode.

Public limits: PDFs up to 20 MB and 60 references, 3 new papers per visitor per hour, and a daily cap on Claude spend.

## Design docs

The project was planned under its working name, Jenga, so the file names still say so.

- Spec: [`docs/superpowers/specs/2026-11-27-jenga-design.md`](docs/superpowers/specs/2026-11-27-jenga-design.md)
- Plans: [core](docs/superpowers/plans/2026-11-27-jenga-core.md) · [tower](docs/superpowers/plans/2026-11-27-jenga-tower.md) · [pipeline](docs/superpowers/plans/2026-11-28-jenga-pipeline.md) · [UI redesign](docs/superpowers/plans/2026-11-29-jenga-ui-redesign.md)

## Built with

Python, FastAPI, PyMuPDF, pydantic · TypeScript, Next.js, React, Tailwind · OpenAlex, Crossref, PubMed, Europe PMC, Retraction Watch data · Claude (extraction, grading and adjustments), with development done alongside Claude Code.

By [Michael Nguyen](https://github.com/michvinh-7).
