# Topple pipeline

FastAPI service that turns an uploaded paper (PDF, pasted text or a DOI) into a citation graph: it extracts claims and conclusions with Claude, resolves and checks each reference against Crossref/OpenAlex (retractions, abstracts; Europe PMC for abstracts they lack), has Claude grade whether each source supports the claim citing it, and streams the result to the web app. Scoring itself is the sibling `core/` package (`topple_core`).

## Endpoints

`GET /healthz`, `POST /claims/check` (below), `POST /papers`, `GET /papers/{id}/events` (server-sent events), `GET /papers/{id}/graph`, `GET /papers/{id}/report`, `POST /papers/{id}/pull`, `POST /papers/{id}/override`, `PUT /papers/{id}/overrides`, `GET /library` and `POST /library/{id}/open` (below). Request and event shapes are defined in [`contract/events.md`](../contract/events.md).

## Library (search finished papers)

`GET /library?q=&limit=` lists finished papers (summaries only: title, DOI, counts, retractions; newest first, `limit` 1–100, `q` words must all appear in the title or DOI). Only papers checked **by DOI**, plus the demo, are listed: uploaded PDFs and pasted text are someone's own material and never are. `POST /library/{id}/open` gives the caller a **copy** (source kind `copy`, no overrides or pulls, no client IP so it doesn't use up their new-paper allowance) and returns its id, so one visitor's edits never change the shared paper; the demo is returned as itself (read-only). 30 opens per IP per hour. Copies are not listed again and expire with the usual retention.

**Owner view.** Set `ADMIN_TOKEN` (16+ characters; shorter or unset = off) and send it as the `X-Topple-Admin` header: `GET /library` then also lists uploaded PDFs and pasted text (each row has `source`: `doi`, `pdf` or `text`), and `/library/{id}/open` can copy them. A wrong token is a 403 (never a silent fallback to the visitor view), and 10 wrong guesses per IP per hour are answered with 429. The web app sends it only to the library endpoints, from Settings → Owner access.

## Claim checks for short text (Topple Live)

`POST /claims/check` with `{"text": "..."}` (up to 5,000 characters) checks the claims in a paragraph and answers synchronously with one mini tower per claim. It is for the browser extension, and it doesn't touch the paper routes or their 3-per-hour limit.

- **Claims:** Claude picks out up to 6 checkable claims (copied verbatim) and any sources each one names (`claims.py`).
- **Evidence:** a source the text names is looked up with `resolve_reference`. If a registry has an answer for it (found, or positively not found, like a made-up DOI) it is `central` (weakest link). If no registry could look it up (chatbots often cite just "Smith et al., 2020"), it can't be scored and is `context`. A claim with no `central` source gets the top 3 OpenAlex search hits that have an abstract, as `context` (averaged, so mixed findings wobble rather than fall). Retracted works are filtered out of the search, and any the retraction check still catches are dropped before grading; a retracted source the text names still counts. The search uses 3-8 keywords Claude writes for each claim during extraction (returned as `query`), falling back to the claim's own text. Search results are cached for 24 h.
- **Checks:** the existing `check_notices`, `grade_edge` (verbatim-quote rule included) and `compute_stability`, unchanged.
- **Number check** (`numbers.py`): the figures in a claim (45%, 3-fold, 1,200, p < 0.05; not years or citation numbers) are looked for in the abstracts of the sources graded supported or partly, matching 45% to 0.45. Returned as `numbers: {"status": "no_figures" | "no_support" | "confirmed" | "unconfirmed", "figures": [{"text", "found_in": [source ids]}]}`. It catches a real, on-topic citation with an invented statistic. It is plain text matching with no model involved, and it doesn't change the verdict or the score, which stay identical to the tower engine's.
- **Response:** `{"claims": [{"id", "text", "span": [start, end] | null, "verdict": "supported" | "shaky" | "unsupported" | "unverified", "state", "score", "origins": {source id: "named" | "found"}, "query": str | null, "numbers", "graph"}], "usage": {"seconds", "cost_usd"}}`. `span` locates the claim in the submitted text for highlighting; `graph` follows `contract/graph.schema.json` (citation and claim layers only).
- **Trying it:** `python -m topple_pipeline.live_eval` runs the sample paragraphs in `eval/live/` through a server and prints time, cost and verdicts per claim (see `eval/live/README.md`).
- **Limits:** 30 checks per IP per hour (in memory), 3 at once, $0.50 Claude spend per check, 120 s timeout, and the same daily spend cap. The visitor's own key headers below work here too.

## Visitor's own key (Anthropic or Gemini)

A visitor can use their own provider key from the web app's Settings tab. The web app sends it with `POST /papers` in request headers; the server uses it for that one run and never stores or logs it.

| Header | Meaning |
| --- | --- |
| `X-Topple-Provider` | `anthropic` or `gemini`. Required with a key. |
| `X-Topple-Key` | The visitor's API key. Without it the site's own `ANTHROPIC_API_KEY` is used. |
| `X-Topple-Extract-Model`, `X-Topple-Grade-Model` | Model names for extraction and grading (default: the site's models). |
| `X-Topple-Run-Budget` | USD one run may spend grading, above 0 and at most 50. |
| `X-Topple-Max-Graded-Links` | Links graded in one run, never more than the server's `MAX_GRADED_LINKS`. |
| `X-Topple-Contact` | Contact email for the registries' polite pool, for that run only. |

Visitor-key runs do not count against `DAILY_SPEND_CAP_USD` (the visitor pays), skip the daily-cap check, and still go through the per-IP rate limit and the concurrency limits. `POST /settings/test` makes one tiny call with the same headers (20 per IP per hour). Gemini prices in `claude.py` come from snapshots of Google's pricing page; an unlisted model is priced at the most expensive known model, which only makes budgets stricter. The Gemini path has been tested against a mocked API, not a live key.

## Environment variables

See `.env.example`. Secrets are marked; set them in the host's dashboard, never in the repo or the image.

| Variable | Default | Secret | Meaning |
| --- | --- | --- | --- |
| `DATABASE_URL` | `sqlite:///./topple.db` | yes | SQLAlchemy URL. In production the Supabase **pooled** Postgres connection string; `postgres://` and `postgresql://` are rewritten to the psycopg 3 driver, with prepared statements off (pgbouncer transaction mode); Prisma-style params `pgbouncer`, `connection_limit`, `pool_timeout` and `schema` are dropped. |
| `ANTHROPIC_API_KEY` | none | yes | Key for extraction and grading. Without it, runs fail with a clear message. |
| `ALLOWED_ORIGINS` | `http://localhost:3000` | no | Comma-separated CORS origins: the exact web origin(s), scheme and host, no trailing slash. |
| `CONTACT_EMAIL` | none | no (personal) | Put in the User-Agent sent to Crossref/OpenAlex (their polite pool). Crossref searches, including retraction checks, queue at 1 per second without it and 3 with it. |
| `OPENALEX_API_KEY` | none | no (secret) | Free key from openalex.org/settings/api, sent as `api_key` on OpenAlex calls. Without one, OpenAlex's small shared daily budget applies and lookups can fail. |
| `EXTRACT_MODEL` | `claude-sonnet-5-5` | no | Model for claim extraction. |
| `GRADE_MODEL_PUBLIC` | `claude-sonnet-5-5` | no | Model for grading public uploads. |
| `GRADE_MODEL_DEMO` | `claude-opus-5-5` | no | Model for grading the demo paper (precompute). |
| `DAILY_SPEND_CAP_USD` | `10.0` | no | Daily Claude spend cap (UTC day), tracked in the database `spend` table. |
| `RUN_BUDGET_USD` | `2.00` | no | Claude spend one paper may use (extraction included). Once reached, its remaining links are left ungraded. |
| `MAX_GRADED_LINKS` | `200` | no | Citation links graded per paper, central links first, then context, in claim order. The rest are left ungraded. |
| `MAX_LINKS` | `400` | no | Citation links kept per paper (extraction also keeps at most 8 cited references per claim and 20 supporting claims per conclusion). |
| `PARSE_MEMORY_MB` | `391` | no | Virtual-memory limit (RLIMIT_AS, enforced on Linux) of the child process that parses a PDF. See operating notes. |
| `PARSE_TIMEOUT_S` | `60` | no | Wall-clock limit for parsing one PDF ("This PDF took too long to read"). |
| `UPLOAD_DIR` | `./uploads` | no | Where uploaded and fetched PDFs are kept until retention expires. Must be writable. |
| `RETENTION_DAYS` | `7` | no | Papers (and their files) older than this are deleted. The demo paper is never deleted. |
| `TRUSTED_PROXY_HOPS` | `1` | no | Proxies in front of the service that append to `X-Forwarded-For`. See operating notes. |
| `PORT` | `8000` (image) | no | Listen port used by the Docker `CMD`; Render sets it. |

## The `topple` command

After `pip install -e pipeline` there is a `topple` command with plain-language help:

```
topple               what you can do, and a first-time checklist
topple doctor        check your setup (free, offline)
topple serve         start the API server (--port, --reload)
topple precompute    build the demo paper (spends Claude money)
topple eval          measure accuracy on your labelled examples (spends Claude money)
```

Add `--help` to any command for examples. The older `python -m topple_pipeline.precompute` and `python -m topple_pipeline.eval` forms still work.

## Run locally

From the repo root, in a Python 3.12+ venv (`core` is installed separately; `pipeline` does not depend on it in its metadata). Only psycopg 3 is supported as the Postgres driver.

```sh
pip install -c pipeline/constraints.txt "pydantic==2.13.5" -e core -e "pipeline[dev]"
cd pipeline   # the next commands run from pipeline/
DATABASE_URL=sqlite:///./topple.db UPLOAD_DIR=./uploads ANTHROPIC_API_KEY=... uvicorn topple_pipeline.main:app --reload
pytest -q
```

Nothing loads a `.env` file by itself: export the variables, or pass `uvicorn --env-file .env`.

**Pinned dependencies:** `pipeline/constraints.txt` pins every runtime dependency (of `pipeline` and `core`) to the versions the test suite passed with; the Docker image and CI install with `-c pipeline/constraints.txt`. To upgrade: in a fresh venv run `pip install "pydantic==2.13.5" -e core -e "pipeline[dev]"` without the constraints, run the tests, then replace the list in `constraints.txt` with `pip freeze` minus the dev tools (`pytest`, `pytest-asyncio`, `iniconfig`, `pluggy`, `Pygments`) and the two `-e` lines, and update the date in its header.

The local sqlite file `topple.db` and `uploads/` are git- and docker-ignored. Live tests (`-m live`) are skipped unless their env vars are set: `TOPPLE_PG_URL` (a throwaway Postgres, for `tests/test_store_postgres.py`; it drops and recreates the store's tables) and `TOPPLE_LIVE=1` with `TOPPLE_API_URL` (`tests/test_live.py`).

Docker, from the repo root: `docker build -f pipeline/Dockerfile -t topple-pipeline .` then `docker run --rm -p 8000:8000 -e PORT=8000 -e DATABASE_URL=sqlite:////tmp/j.db topple-pipeline`.

## Demo paper

The web app ships a demo tower; to precompute a real one (spends Claude money). Run from the **repo root**, with `ANTHROPIC_API_KEY` and, to load it into production, the production `DATABASE_URL` in the environment:

```sh
python -m topple_pipeline.precompute <paper.pdf> --id demo --out web/public/papers/demo.json
```

It meters its Claude calls into the `spend` table of that database, so an Opus demo run against production eats into that UTC day's public `DAILY_SPEND_CAP_USD`. It has its own per-run limits for this operator-run, Opus-graded demo, which override the public `RUN_BUDGET_USD` / `MAX_GRADED_LINKS` for this command only (the server's settings are not changed): `--run-budget USD` (default 25.0; Opus grading costs roughly $0.05 per link) and `--max-graded-links N` (default 400). If any link still comes out "Not graded" (run budget, link limit or the daily cap), it prints a `WARNING: N links were not graded (...)` to stderr naming the limit, and exits **3** without replacing the demo and without writing `--out`; the previous demo stays untouched. Rerun with a higher limit, or pass `--allow-ungraded` to keep the incomplete demo anyway (it still warns). Exit codes: 0 ok, 1 the run failed, 2 bad usage or setup, 3 links left ungraded. It runs under a temporary id and replaces the old demo only after success. It stores the paper as `demo` in the database named by `DATABASE_URL` (the API serves `/papers/demo` from the database) and writes `web/public/papers/demo.json` (the website home page uses this static file). To publish: commit the exported `web/public/papers/demo.json`, update `DEMO_PAPER` (the home page caption) in `web/lib/site.ts` to match, and redeploy Vercel.

## Deploy hand-off (owner, in order)

1. Set a **monthly spend limit** on the Anthropic workspace that owns the key. This is the hard ceiling. The app's own `DAILY_SPEND_CAP_USD` is a daily guard recorded in the database (so it survives restarts); it stops new runs once reached and stops grading in runs already started (their remaining links come out "Not graded"), but it cannot stop spend that bypasses this service.
2. Create the Supabase project and copy the **pooled** connection string (transaction pooler, port 6543). URL-encode special characters in the database password (`@` `:` `/` `#` `?` `%` become `%40` `%3A` `%2F` `%23` `%3F` `%25`). Pick a Render region close to the Supabase project.
3. Create the Render service from `render.yaml` (New > Blueprint). `plan: starter` is billed from the moment the Blueprint is created; the free plan spins down, which kills in-flight runs and cold-starts the next request, so the plan is your cost decision. Set the `sync: false` variables: `ANTHROPIC_API_KEY`, `DATABASE_URL`, `CONTACT_EMAIL`, `OPENALEX_API_KEY`, and `ALLOWED_ORIGINS`: list **each** web origin separately, comma-separated (the production `*.vercel.app` URL, preview URLs and any custom domain are different origins), exact scheme and host, **no trailing slash**. A CORS failure shows up in the **browser console**, not in the API logs.
4. Check `https://<render host>/healthz` returns `{"ok":true}`.
5. Load the demo paper if you want `/papers/demo` served: see "Demo paper" above.
6. Set `NEXT_PUBLIC_API_URL` in Vercel to the Render URL and **redeploy** the web app: the value is baked in at build time.
   Deploy (and redeploy) while the service is idle: a new instance marks every run the old one still had in flight as failed ("The check was interrupted by a restart").
7. Run the smoke test from `pipeline/`: `TOPPLE_LIVE=1 TOPPLE_API_URL=https://<render host> pytest -m live -s` (optionally `TOPPLE_LIVE_DOI=<doi>`, `TOPPLE_LIVE_TIMEOUT=<seconds>`). It spends a little Claude money and counts toward the **3 papers per IP per hour** limit; a 429 means wait an hour, or `TRUSTED_PROXY_HOPS` is wrong (all visitors share one IP). It passes when a graph arrives, validates, has at least one citation, and the stored graph and markdown report match; it does not require any citation to be `ok`. A failure at fetch or resolve may be the chosen paper, not the deploy: the default DOI is unverified, so try another open-access paper (for example from PLOS ONE or eLife with a modest reference list) via `TOPPLE_LIVE_DOI`.
8. Run two real papers through the deployed service, one with about 20 references and one with about 60, and record the extract latency (the time between the `extract` stage's start and done events) and the day's spend for each (the `spend` table). Extraction has a 240 s limit and a timeout is not retried; if extraction gets near 240 s, the next step is streaming the extract call. Also check that both PDFs parse (a "Couldn't read this PDF" on a normal paper means `PARSE_MEMORY_MB` is too low for this host).

## Operating notes

- **Run exactly one instance with one uvicorn worker.** Run locks, the event bus, run slots and the pending-run count live in process memory. The image starts `--workers 1`; `render.yaml` sets `numInstances: 1`.
- **`TRUSTED_PROXY_HOPS`** is how many trusted proxies append to `X-Forwarded-For`; the client IP (used only for the per-IP limit) is that many entries from the right, and must parse as an IP, else the socket peer is used. `1` is meant for Render's proxy; `0` ignores the header (use it with no proxy). Verify once after deploy that Render appends the client IP as the last entry (for example, check that two different clients are not counted as one IP), because a wrong value lets clients dodge or share the per-IP limit.
- **Database pool:** each worker keeps a SQLAlchemy pool of 5 connections plus 10 overflow, fine behind Supabase's pooler.
- **Retention:** papers older than `RETENTION_DAYS` and their uploaded files are deleted at startup and every 6 hours. The demo paper is kept. On startup any paper left queued or running is marked failed ("The check was interrupted by a restart"). The upload directory is ephemeral on Render, which is fine: files are only kept for retention.
- **PDF parsing is isolated.** The server never parses a PDF itself: each one is parsed in a child process (`python -I -m topple_pipeline.parse_worker`) limited to `PARSE_MEMORY_MB` of virtual memory and to CPU time, with a `PARSE_TIMEOUT_S` wall-clock limit, and is killed on timeout, failure or cancellation. A PDF that needs more ("Couldn't read this PDF" / "Couldn't read this file as a PDF") or takes too long ("This PDF took too long to read") fails only its own run. Parses run one at a time; extraction and grading of other runs still overlap. PDFs over 300 pages are refused. Measured on Linux (PyMuPDF 2.2, Python 3.12 image): the idle worker is ~90 MB virtual (~47 MB resident); a 40-page paper peaks at ~104 MB virtual and a 16 MB PDF with a 23 MB embedded font at ~166 MB; the default 391 MB is 1.5 x idle + 256 MB. A 23 KB PDF that expands to ~1 GB inside the extractor is stopped at the limit in about a second while the server stays at ~73 MB. `RLIMIT_AS` counts virtual memory, so do not tune the limit to resident memory; the limit is not enforced on macOS (local development).
- **Public limits:** 20 MB PDFs, 300 pages, 60 references per paper (a longer reference list fails the run with "Paper has more than 60 references"), 3 papers per IP per hour, 20 pending (queued plus running) runs, 3 concurrent runs, and the daily spend cap (new runs get a "budget reached" error once it is hit).
- **Abstract figures:** a "contradicted" verdict is shown as cant_verify when the claim states a percentage the abstract does not contain and the deciding quote gives another one without a "no", "not", "neither" or "nor": the full text may report the claim's figure. Some real errors therefore show more weakly. This applies to the paper tower and the eval, not to Topple Live claim checks.
- **Cost bounds:** each run is bounded three ways, all leaving the excess links as cant_verify with a "Not graded: ..." reason (excluded from scoring, so nothing falls because of it, and never cached): at most `MAX_LINKS` (400) citation links are kept, at most `MAX_GRADED_LINKS` (200) are graded, and before every grade call the daily cap and the run's own `RUN_BUDGET_USD` ($2.00, extraction included) are checked. So the daily cap can be overshot by at most (concurrent runs) x `RUN_BUDGET_USD` = 3 x $2 = **$6** by default, plus one extraction per run when extraction alone exceeds the run budget (it always runs) and the up to 5 grade calls per run already in flight when a budget trips (a few cents each). A timeout or 5xx after the server began work may also be billed without visible usage.

## Known limits

- Store calls are synchronous inside the event loop; fine on SQLite; with a remote Postgres measure after deploy.
- A DOI is fetched only when OpenAlex lists an open-access PDF for it; otherwise the run fails with a message asking for an upload.
- References are graded from abstracts only, never full text.
- A found reference without a DOI shows `notice_check: unavailable` in its evidence: a DOI is needed for the Crossref notice check, so only an OpenAlex retraction flag (when OpenAlex found it) can mark it retracted.
- An extracted DOI or PMID that no registry knows is checked again by title before the reference is called not found; a match replaces the bad DOI.
