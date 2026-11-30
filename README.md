# Topple

Topple turns a research paper into a tower of citations, claims and conclusions, then stress-tests it: pull out a source and see which conclusions fall. Scores test the paper's sources, not its own experiments.

## Repo layout

(Code packages keep their original names, `topple_core`, `topple_pipeline` and `@topple/core`, so imports and lockfiles don't change. Only the product name is Topple.)

- `core/` - Python `topple_core`: graph schema, stability scoring, overrides, report (pytest).
- `core-ts/` - `@topple/core`, the TypeScript port of the stability engine (vitest).
- `contract/` - `graph.schema.json` (generated from `core/`) and `events.md` (pipeline event stream).
- `fixtures/towers/` - shared test towers used by both engines.
- `pipeline/` - Python `topple_pipeline`: FastAPI service that builds the graph from a PDF, text or DOI and streams it to the web app (pytest, Dockerfile, [`README`](pipeline/README.md)).
- `render.yaml` - Render blueprint for the pipeline service.
- `web/` - Next.js app: demo tower, block cards, overrides, "Ask Claude" adjust, live mode.
- `docs/superpowers/` - design spec and implementation plans.

## Run

Core (Python):

```sh
cd core
pip install -e . pytest "pydantic==2.13.5"
pytest
# regenerate the contract after schema changes
python -m topple_core.schema > ../contract/graph.schema.json
```

Pipeline (Python 3.12), from the repo root:

```sh
pip install -e core -e "pipeline[dev]"
cd pipeline && pytest -q
```

core-ts and web (Node 22), from the repo root:

```sh
npm ci
npm test -w core-ts
npm test -w web
```

## Deploy

Web on Vercel: [`web/README.md`](web/README.md). Pipeline on Render (from `render.yaml`) with Supabase Postgres: [`pipeline/README.md`](pipeline/README.md).

## Docs

- Spec: [`docs/superpowers/specs/2026-11-27-jenga-design.md`](docs/superpowers/specs/2026-11-27-jenga-design.md)
- Plans: [`docs/superpowers/plans/`](docs/superpowers/plans/)
