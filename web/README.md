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

## Theme, tokens and the product name

- **Themes:** dark by default, light through the toggle. The theme is the `data-theme` attribute on `<html>`, set before first paint by `lib/themeScript.ts`.
- **Tokens:** colours, block colours and fonts are CSS variables at the top of `app/globals.css` (`--ground`, `--panel`, `--line`, `--text`, `--accent`, `--block-holds` and so on), exposed to Tailwind as `bg-panel`, `text-muted`, `border-line` and friends. Change a colour there, not in components. `test/contrast.test.ts` checks text on every block colour in both themes.
- **Product name and copy:** `lib/site.ts` (wordmark, tagline, demo video link, the Topple Live credit and links). Setting `DEMO_VIDEO_URL` shows the hero's "Watch the demo" button.
- **Routes:** `/` (demo tower, upload), `/p/[id]` (a live paper), `/settings` (provider, own key, models, spend limits), `/trust` (what Claude does and doesn't do, measured results), `/live` (the Topple Live extension).

## Measured results (`public/eval-summary.json`)

The home page's number tiles and the table on `/trust` read `public/eval-summary.json`. If the file is missing or fails the strict check in `lib/evalSummary.ts`, none of it renders, so nothing unmeasured is ever shown. Shape:

```json
{
  "date": "2026-12-02",
  "measures": [
    { "id": "retraction_recall", "label": "Retractions caught", "numerator": 197, "denominator": 197,
      "strict": { "numerator": 197, "denominator": 197 }, "how": "One sentence on how it was measured." }
  ],
  "limits": ["Limits to state wherever the numbers appear."]
}
```

Tiles show only measures with the ids `retraction_recall`, `clean_flagged` and `fabrication_caught`. Build the file from `eval/results.md` after each run, keep the limits from `eval/HANDOFF.md`, and do not add a measure that was not run.

## Checking the UI

`npm test -w web`, `npm run typecheck -w web`, `npm run lint -w web` and `npm run build -w web` are all green. For the browser pass (axe, overflow, console, keyboard focus, reduced motion at 1440 and 390 px, light and dark), build, run `npx next start -p 3100` and drive every route with Playwright and axe-core; it is not part of CI.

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

## History (`/history`)

Papers checked from a device are listed on `/history` with their status and a one-line result. The list lives in that browser's `localStorage` only (`lib/history.ts`): nothing about it is sent to or stored on the server, it doesn't follow a visitor to another device, and it keeps the newest 50. The server deletes papers after `RETENTION_DAYS` (7), so older entries say they may have expired. An entry is added when a paper is uploaded from the home page and kept current while the paper's page is open (title, summary, Done or Failed). A check left running for over an hour shows as Unfinished.

Above it, **Search checked papers** (`components/LibrarySearch.tsx`, `lib/library.ts`) searches the server's library (`GET /library`, see the pipeline README): finished papers anyone checked by DOI, plus the demo. Open makes a private copy on the server (`POST /library/{id}/open`) and goes to it, and the copy is added to this device's list. Uploaded files and pasted text are never in the library. Shown only when `NEXT_PUBLIC_API_URL` is set. The site owner can paste the server's `ADMIN_TOKEN` under Settings → Owner access (`lib/admin.ts`, kept apart from the provider settings and sent only to the library endpoints); the list then includes uploaded papers, labelled DOI, PDF or Pasted.
