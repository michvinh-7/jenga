# Restyle brief: Topple home page and paper page

For a fresh session in `/Users/MV/Desktop/topple`. Use the `frontend-design` skill (installed in `.claude/skills/frontend-design/`). Start with: "Read docs/superpowers/plans/2026-12-02-restyle-brief.md and follow it."

## Goal

Make the first minute of the site look distinctive and intentional, not templated, without changing what the product does. A judge lands on the home page, scrolls the demo tower, and maybe opens a paper. That is what gets restyled.

## Product (so the design fits the subject)

Topple turns a research paper into a tower: cited sources at the bottom, claims in the middle, conclusions on top. It checks each source (exists? retracted? does it say what the claim says?) and shows what wobbles or falls when a source fails. Pull a block out and watch the damage travel up. Audience: researchers, reviewers, students, hackathon judges. Tone: precise, calm, a little theatrical at the one moment that matters (the pull). Tagline today: "Read the paper. Check the foundation."

## Scope

Restyle only:
- Home page: `web/app/page.tsx`, `web/components/Hero.tsx`, `HeroNumbers.tsx`, `ExampleTabs.tsx`, `SiteHeader.tsx`, the "How it works" steps, the upload section (`UploadForm.tsx`), the footer.
- Paper page chrome: `web/app/p/[id]/page.tsx`, `ProgressStrip.tsx`, `TallyPanel.tsx`, `Legend.tsx`, `WhatHappened.tsx`, the `PaperView.tsx` frame.

Do NOT restyle: `/trust`, `/history`, `/settings`, the extension.

## Must not change

- **Block colours and their meaning** (`--block-holds`, `--block-wobbling`, `--block-fallen`, `--block-unscored`, `--block-own`, `--block-ink` in `web/app/globals.css`). Green/yellow/red/hatched-grey encode state, and `web/test/contrast.test.ts` checks text on each in both themes. Restyle *around* them. If you must tint them, the contrast test must still pass.
- Tower geometry and animation (`lib/layout.ts`, `Tower.tsx`, `Block.tsx`, `lib/motion.ts`). The wobble and fall is the memorable moment; keep it, and keep `prefers-reduced-motion` behaviour.
- Behaviour, routes, data flow, copy that states facts (the eval numbers and their caveats on the trust page link, "Scores test the paper's sources, not its own experiments").
- Accessibility floor: visible keyboard focus, colour contrast, reduced motion, works at 390 px with no sideways scroll, light and dark themes both.

## How to change the look cheaply

1. **Tokens first.** Colours, block colours and fonts are CSS variables at the top of `web/app/globals.css`, exposed to Tailwind (`bg-panel`, `text-muted`, `border-line`, `font-serif`...). Fonts are loaded in `web/app/layout.tsx` (Inter, JetBrains Mono, Instrument Serif via `next/font/google`). Change values there, not per component.
2. Then adjust only the hero, header, stat cards, section rhythm and upload block.
3. Components use a small Tailwind kit in `web/components/ui/` (Button, Badge, Sheet, Tooltip). Change those once.

## Things the skill flags that this site currently does (decide on purpose, keep or change)

- Tracked ALL-CAPS mono labels ("2 SOURCES · 1 RETRACTED", "LEGEND", "WHAT THIS CHECK FOUND", "ASK CLAUDE TO ADJUST").
- Numbered "STEP 1/2/3" markers (the content really is a sequence, so these may stay).
- A row of three big-number stat cards with a small label.
- Middle-dot meta strings and a monospace face for small data labels.
- One headline with the second line in italic serif.

## Process (keep it cheap)

1. **Plan, no code.** One message: 4 to 6 named hex colours, the typefaces and their roles, a layout concept with an ASCII wireframe of the home page (desktop and phone), and 3 principles. Then review it against the brief as the skill says, and revise anything that reads as a default. **Stop and wait for approval.** Do not build before it.
2. **Optional preview.** If I want to compare two directions, make one static HTML mock of the hero and demo section, one file, no tests.
3. **Build** on a branch `feat/restyle` from `master`. Tokens, then components.
4. **Check lightly while iterating:** one desktop (1440) and one phone (390) viewport screenshot per round, not full-page. Run only the affected tests while iterating (`npx vitest run --root web test/home.test.tsx`). Playwright with system Chrome: `/Applications/Google Chrome.app/Contents/MacOS/Google Chrome`.
5. **Before finishing, once:** `npm test -w web`, `npm run typecheck -w web`, `npm run lint -w web`, `npm run build -w web`, plus an axe pass at 1440 and 390 in light and dark (0 violations, no overflow).
6. Tests that match on text (`web/test/home.test.tsx`, `trust.test.tsx`) may need small updates if copy changes. Update the tests, not the facts.   
7. Commit on the branch, push, open a PR to `master`. Do not merge.

## Time box

Finish by Friday 4 Dec. Feature freeze is Sunday 6 Dec. If it is half done by Friday evening, do not merge it; ship the current look.

## Local setup reminders

- API: `.venv/bin/topple serve` (reads `.env`); web: `npm run dev -w web` (reads `web/.env.local`). Without `NEXT_PUBLIC_API_URL` the site runs demo-only, which is enough for restyling the home page.
- The user's untracked eval files (`eval/`, `eval_big/`) and `topple.db` are not part of this work. Do not touch or commit them.
