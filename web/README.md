# Jenga web

Next.js app that shows a paper as a tower of citations, claims and conclusions with stability scores. It ships a demo paper, block cards, overrides, and an "Ask Claude" adjust flow (`/api/adjust`). With a pipeline API configured it also accepts uploads (live mode).

## Environment variables

See `.env.example`.

| Variable | Scope | Purpose |
| --- | --- | --- |
| `NEXT_PUBLIC_API_URL` | public, optional | Pipeline API URL. Unset = demo-only mode: uploads are hidden and the page says "Uploads open when the pipeline is live". |
| `ANTHROPIC_API_KEY` | server-only | Used by `/api/adjust`. Never prefix with `NEXT_PUBLIC_`. Without it, "Ask Claude" returns "Adjust is not configured". |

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
- Enable "Include source files outside of the Root Directory" (the app imports `../core-ts` and `../contract`)
- Install command: `cd .. && npm ci`
- Build command: `npm run build`
- Node.js version: 22
- Environment variable: `ANTHROPIC_API_KEY` (server-side only)

## Known limits

- The adjust limiter (10 per paper) is in-memory per server instance. On serverless it is per instance and resets on cold start.
- The demo paper is a sample until the real demo paper exists.

## Hand-off checklist

1. Import the repo in Vercel with the settings above.
2. Set `ANTHROPIC_API_KEY`.
3. Deploy.
4. Confirm the demo paper loads at the public URL in under 3 s.
