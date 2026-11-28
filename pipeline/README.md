# Jenga pipeline

FastAPI service that turns an uploaded paper (PDF, pasted text or a DOI) into a citation graph: it extracts claims and conclusions with Claude, resolves and checks each reference against Crossref/OpenAlex (retractions, abstracts), has Claude grade whether each source supports the claim citing it, and streams the result to the web app. Scoring itself is the sibling `core/` package (`jenga_core`).

## Endpoints

`GET /healthz`, `POST /papers`, `GET /papers/{id}/events` (server-sent events), `GET /papers/{id}/graph`, `GET /papers/{id}/report`, `POST /papers/{id}/pull`, `POST /papers/{id}/override`, `PUT /papers/{id}/overrides`. Request and event shapes are defined in [`contract/events.md`](../contract/events.md).

## Environment variables

See `.env.example`. Secrets are marked; set them in the host's dashboard, never in the repo or the image.

| Variable | Default | Secret | Meaning |
| --- | --- | --- | --- |
| `DATABASE_URL` | `sqlite:///./jenga.db` | yes | SQLAlchemy URL. In production the Supabase **pooled** Postgres connection string; `postgres://` and `postgresql://` are rewritten to the psycopg 3 driver, with prepared statements off (pgbouncer transaction mode); Prisma-style params `pgbouncer`, `connection_limit`, `pool_timeout` and `schema` are dropped. |
| `ANTHROPIC_API_KEY` | none | yes | Key for extraction and grading. Without it, runs fail with a clear message. |
| `ALLOWED_ORIGINS` | `http://localhost:3000` | no | Comma-separated CORS origins: the exact web origin(s), scheme and host, no trailing slash. |
| `CONTACT_EMAIL` | none | no (personal) | Put in the User-Agent sent to Crossref/OpenAlex (their polite pool). |
| `EXTRACT_MODEL` | `claude-sonnet-5-5` | no | Model for claim extraction. |
| `GRADE_MODEL_PUBLIC` | `claude-sonnet-5-5` | no | Model for grading public uploads. |
| `GRADE_MODEL_DEMO` | `claude-opus-5-5` | no | Model for grading the demo paper (precompute). |
| `DAILY_SPEND_CAP_USD` | `10.0` | no | Daily Claude spend cap (UTC day), tracked in the database `spend` table. |
| `UPLOAD_DIR` | `./uploads` | no | Where uploaded and fetched PDFs are kept until retention expires. Must be writable. |
| `RETENTION_DAYS` | `7` | no | Papers (and their files) older than this are deleted. The demo paper is never deleted. |
| `TRUSTED_PROXY_HOPS` | `1` | no | Proxies in front of the service that append to `X-Forwarded-For`. See operating notes. |
| `PORT` | `8000` (image) | no | Listen port used by the Docker `CMD`; Render sets it. |

## Run locally

From the repo root, in a Python 3.12+ venv (`core` is installed separately; `pipeline` does not depend on it in its metadata). Only psycopg 3 is supported as the Postgres driver.

```sh
pip install -e core -e "pipeline[dev]"
cd pipeline   # the next commands run from pipeline/
DATABASE_URL=sqlite:///./jenga.db UPLOAD_DIR=./uploads ANTHROPIC_API_KEY=... uvicorn jenga_pipeline.main:app --reload
pytest -q
```

The local sqlite file `jenga.db` and `uploads/` are git- and docker-ignored. Live tests (`-m live`) are skipped unless their env vars are set: `JENGA_PG_URL` (a throwaway Postgres, for `tests/test_store_postgres.py`; it drops and recreates the store's tables) and `JENGA_LIVE=1` with `JENGA_API_URL` (`tests/test_live.py`).

Docker, from the repo root: `docker build -f pipeline/Dockerfile -t jenga-pipeline .` then `docker run --rm -p 8000:8000 -e PORT=8000 -e DATABASE_URL=sqlite:////tmp/j.db jenga-pipeline`.

## Demo paper

The web app ships a demo tower; to precompute a real one (spends Claude money). Run from the **repo root**, with `ANTHROPIC_API_KEY` and, to load it into production, the production `DATABASE_URL` in the environment:

```sh
python -m jenga_pipeline.precompute <paper.pdf> --id demo --out web/public/papers/demo.json
```

It runs under a temporary id and replaces the old demo only after success. It stores the paper as `demo` in the database named by `DATABASE_URL` (the API serves `/papers/demo` from the database) and writes `web/public/papers/demo.json` (the website home page uses this static file). To publish: commit the exported `web/public/papers/demo.json` and redeploy Vercel.

## Deploy hand-off (owner, in order)

1. Set a **monthly spend limit** on the Anthropic workspace that owns the key. This is the hard ceiling. The app's own `DAILY_SPEND_CAP_USD` is a daily guard recorded in the database (so it survives restarts); it stops new runs once reached, but runs already started finish, and it cannot stop spend that bypasses this service.
2. Create the Supabase project and copy the **pooled** connection string (transaction pooler, port 6543). URL-encode special characters in the database password (`@` `:` `/` `#` `?` `%` become `%40` `%3A` `%2F` `%23` `%3F` `%25`). Pick a Render region close to the Supabase project.
3. Create the Render service from `render.yaml` (New > Blueprint). `plan: starter` is billed from the moment the Blueprint is created; the free plan spins down, which kills in-flight runs and cold-starts the next request, so the plan is your cost decision. Set the `sync: false` variables: `ANTHROPIC_API_KEY`, `DATABASE_URL`, `CONTACT_EMAIL`, and `ALLOWED_ORIGINS`: list **each** web origin separately, comma-separated (the production `*.vercel.app` URL, preview URLs and any custom domain are different origins), exact scheme and host, **no trailing slash**. A CORS failure shows up in the **browser console**, not in the API logs.
4. Check `https://<render host>/healthz` returns `{"ok":true}`.
5. Load the demo paper if you want `/papers/demo` served: see "Demo paper" above.
6. Set `NEXT_PUBLIC_API_URL` in Vercel to the Render URL and **redeploy** the web app: the value is baked in at build time.
7. Run the smoke test from `pipeline/`: `JENGA_LIVE=1 JENGA_API_URL=https://<render host> pytest -m live -s` (optionally `JENGA_LIVE_DOI=<doi>`, `JENGA_LIVE_TIMEOUT=<seconds>`). It spends a little Claude money and counts toward the **3 papers per IP per hour** limit; a 429 means wait an hour, or `TRUSTED_PROXY_HOPS` is wrong (all visitors share one IP). It passes when a graph arrives, validates, has at least one citation, and the stored graph and markdown report match; it does not require any citation to be `ok`. A failure at fetch or resolve may be the chosen paper, not the deploy: the default DOI is unverified, so try another open-access paper (for example from PLOS ONE or eLife with a modest reference list) via `JENGA_LIVE_DOI`.

## Operating notes

- **Run exactly one instance with one uvicorn worker.** Run locks, the event bus, run slots and the pending-run count live in process memory. The image starts `--workers 1`; `render.yaml` sets `numInstances: 1`.
- **`TRUSTED_PROXY_HOPS`** is how many trusted proxies append to `X-Forwarded-For`; the client IP (used only for the per-IP limit) is that many entries from the right, and must parse as an IP, else the socket peer is used. `1` is meant for Render's proxy; `0` ignores the header (use it with no proxy). Verify once after deploy that Render appends the client IP as the last entry (for example, check that two different clients are not counted as one IP), because a wrong value lets clients dodge or share the per-IP limit.
- **Database pool:** each worker keeps a SQLAlchemy pool of 5 connections plus 10 overflow, fine behind Supabase's pooler.
- **Retention:** papers older than `RETENTION_DAYS` and their uploaded files are deleted at startup and every 6 hours. The demo paper is kept. On startup any paper left queued or running is marked failed ("The check was interrupted by a restart"). The upload directory is ephemeral on Render, which is fine: files are only kept for retention.
- **Public limits:** 20 MB PDFs, 60 references per paper (a longer reference list fails the run with "Paper has more than 60 references"), 3 papers per IP per hour, 20 pending (queued plus running) runs, 3 concurrent runs, and the daily spend cap (new runs get a "budget reached" error once it is hit; up to 3 in-flight runs may overshoot it slightly).

## Known limits

- PDF parsing has no wall-clock limit, so a hostile PDF can occupy a run slot (at most 3 slots).
- A DOI is fetched only when OpenAlex lists an open-access PDF for it; otherwise the run fails with a message asking for an upload.
- References are graded from abstracts only, never full text.
