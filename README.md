# Jenga

Jenga (a working name; "Jenga" is a trademark, used here only as a pitch metaphor until a product name is chosen) turns a research paper into a tower of citations, claims and conclusions, then stress-tests it: pull out a source and see which conclusions fall. Scores test the paper's sources, not its own experiments.

## Repo layout

- `core/` - Python `jenga_core`: graph schema, stability scoring, overrides, report (pytest).
- `core-ts/` - `@jenga/core`, the TypeScript port of the stability engine (vitest).
- `contract/` - `graph.schema.json` (generated from `core/`) and `events.md` (pipeline event stream).
- `fixtures/towers/` - shared test towers used by both engines.
- `web/` - Next.js app: demo tower, block cards, overrides, "Ask Claude" adjust, live mode.
- `docs/superpowers/` - design spec and implementation plans.

## Run

Core (Python):

```sh
cd core
pip install -e . pytest "pydantic==2.13.5"
pytest
# regenerate the contract after schema changes
python -m jenga_core.schema > ../contract/graph.schema.json
```

core-ts and web (Node 22), from the repo root:

```sh
npm ci
npm test -w core-ts
npm test -w web
```

## Deploy

See [`web/README.md`](web/README.md).

## Docs

- Spec: [`docs/superpowers/specs/2026-11-27-jenga-design.md`](docs/superpowers/specs/2026-11-27-jenga-design.md)
- Plans: [`docs/superpowers/plans/`](docs/superpowers/plans/)
