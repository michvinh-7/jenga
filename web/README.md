# Topple web

Next.js app that shows a paper as a tower of citations, claims and conclusions with stability scores. It ships a demo paper, block cards, overrides, and an "Ask Claude" adjust flow (`/api/adjust`). With a pipeline API configured it also accepts uploads (live mode).

## Environment variables

See `.env.example`.

| Variable | Scope | Purpose |
| --- | --- | --- |
| `NEXT_PUBLIC_API_URL` | public, optional | Pipeline API URL. Read at build time, so changing it needs a redeploy. Unset = demo-only mode: uploads are hidden and the page says "Uploads open when the pipeline is live". |
| `ANTHROPIC_API_KEY` | server-only | Used by `/api/adjust`. Never prefix with `NEXT_PUBLIC_`. Without it, "Ask Claude" returns "Adjust is not configured". |
| `ADJUST_DAILY_LIMIT` | server-only, optional | Global cap on `/api/adjust` calls per UTC day, per server instance. Default 200. |

## Run locally

From the repo root (npm workspaces, one root lockfile):

```sh
npm ci
npm run dev -w web
npm test -w web
npm run typecheck -w web
npm run build -w web
```

## Deploy on Vercel

Project settings:

- Root directory: `web`
- Enable "Include source files outside of the Root Directory". Scoring comes in through `@topple/core`, a `file:../core-ts` dependency that npm links into the root `node_modules` (a workspace package outside `web`), and `web/lib/adjust.ts` imports `../../contract/graph.schema.json` directly. Both live outside the Root Directory.
- Install command: `cd .. && npm ci`
- Build command: `npm run build`
- Node.js version: 22
- Environment variables: `ANTHROPIC_API_KEY` (server-side only), optionally `ADJUST_DAILY_LIMIT`

## Known limits

- `/api/adjust` limits, all in-memory **per server instance** (on serverless each instance counts on its own and resets on cold start; shared limits would need a store such as Upstash/KV):
  - 10 requests per client IP per paper;
  - 20 requests per client IP per rolling hour;
  - `ADJUST_DAILY_LIMIT` (default 200) requests per UTC day in total.
  - Each limit answers 429 with a readable message. The client IP is the first `x-forwarded-for` entry, else `x-real-ip`, else "unknown"; it is used only for rate limiting.
  - Request bodies are capped at 128 KB (counted while reading) and Claude calls time out after 60 s.
  - These are not a spend ceiling. The hard ceiling is the monthly spend limit on the Anthropic workspace (hand-off step 3).
- The demo paper is a sample until the real demo paper exists.

## Hand-off checklist

1. Import the repo in Vercel with the settings above.
2. Set `ANTHROPIC_API_KEY` (and `ADJUST_DAILY_LIMIT` if 200 a day per instance is wrong).
3. Set a monthly spend limit on the Anthropic workspace that owns this key. That is the hard ceiling; the in-app limits are per instance.
4. Deploy.
5. Confirm the demo paper loads at the public URL in under 3 s.
