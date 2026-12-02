# Topple UI redesign: implementation plan

> For agentic workers: execute with superpowers:subagent-driven-development, one task at a time. Steps use checkbox syntax.

**Goal:** Turn the approved dark mockup (canvas https://claude.ai/artifact/4VpnUQsTdT3RuU54kpUEC7, boards 1 to 10) into the real web app, without changing what the app does.

**Binding inputs**
- Mockup: boards "1 Home, dark" (Main), "2 Live build", "3 The pull moment", "4 Evidence card", "5 Trust page", "6 Empty and error states", "7 Design tokens", "8 Phone: home", "9 Phone: evidence card". Board "1b Home, light" is not built; the light *theme* is.
- Wire contract `contract/graph.schema.json` and `contract/events.md` do not change in this plan.
- Spec `docs/superpowers/specs/2026-11-27-jenga-design.md` stays the authority on behaviour.
- Deadline: submission Mon 7 Dec 2026, 5:00 pm EST. This plan targets done by Fri 4 Dec so deploy, demo paper, eval and video get the weekend.

**Rules for every task**
- Behaviour does not change. Component props, `lib/` logic, override semantics and the event handling stay as they are unless a task says so.
- Existing tests keep their meaning. A test may change only because visible copy or structure changed on purpose, and the task says which.
- Accessible names (`aria-label`s such as "Evidence tower", "Block details", "Ref 3 — fallen") stay, unless the task changes one and updates its test.
- Every task ends with `npm test -w web`, `npm run typecheck -w web`, `npm run lint -w web` (known to fail today on pre-existing issues; the task must not add new ones) and `npm run build -w web` green, then a commit.
- No numbers that are not measured. Eval and cost figures appear only when real data exists (Task 7). No placeholder text ships.
- Colour contrast is tested in code (Task 2), not eyeballed.

**Decisions already made (from approval)**
- Tailwind v4 and shadcn-style components, copied by hand (not the CLI) from the pieces we need.
- Dark theme by default, light theme available through a toggle.
- One visual concept: structural drawing on a dark ground; red only for fallen or retracted.

**Not in this plan (and why)**
- Cost counter on the live screen. The event stream has no cost field and the contract is binding. Follow-up: an additive optional field, agreed with the pipeline lane.
- Abstract text with the quote highlighted. The contract carries `evidence.quote` but not the abstract. `evidence` allows extra keys, so the pipeline could add one later. v1 shows the verified quote, its source and its link.
- "Activity log" lines like "Ref 4 not found in 3 registries". Only stage start/done, node and edge events exist. v1 narrates stages and shows counts derived from node and edge events.
- Second example tab ("Paper with a retraction") until a second demo paper exists.
- The light home page alternative (board 1b).

---

## Task 1: Foundation (Tailwind, theme, fonts)

**Files:** `web/package.json`, root `package-lock.json`, `web/postcss.config.mjs`, `web/app/globals.css`, `web/app/layout.tsx`, `web/lib/utils.ts`, `web/components/ThemeToggle.tsx`, `web/lib/theme.ts`, tests.

- [ ] Add dev/runtime deps: `tailwindcss`, `@tailwindcss/postcss`, `clsx`, `tailwind-merge`, `class-variance-authority`, `@radix-ui/react-dialog`, `@radix-ui/react-tabs`, `@radix-ui/react-tooltip`.
- [ ] Regenerate the lockfile the same way as commit `c231402` so Linux CI resolves every platform binary. Verify with the CI workflow on the PR, not only locally.
- [ ] `globals.css`: import Tailwind; define tokens as CSS variables on `:root` (dark values, the default) and `:root[data-theme="light"]`; map them with `@theme inline`. Token names and values come from mockup board 7. Keep the old class names working until Task 3 removes them.
- [ ] `layout.tsx`: load Inter, JetBrains Mono and Instrument Serif (italic) with `next/font/google`, expose as CSS variables, add a tiny inline script that sets `data-theme` from `localStorage` before first paint (no flash), `suppressHydrationWarning` on `<html>`.
- [ ] `ThemeToggle`: a real `<button>` with `aria-label` that names the action ("Switch to light theme"), 44 px, persists the choice in `localStorage` inside try/catch.
- [ ] Tests: toggle flips `data-theme` and persists; survives `localStorage` throwing; default is dark.
- [ ] Acceptance: app looks unchanged except fonts and background; build passes; CI green.

## Task 2: Block colours, contrast and motion

**Files:** `web/lib/style.ts`, `web/components/Block.tsx`, `web/lib/motion.ts`, `web/test/style.test.ts`, `web/test/BlockMotion.test.tsx`, `web/test/contrast.ts` (helper).

- [ ] `style.ts`: replace fills with the mockup set (dark: `#5FBF8A` holds, `#E0B023` wobbling, `#EF6A5E` fallen, `#A3ACBC` hatched, `#8EA3C4` own data; light set from board 7). Theme-aware: `stateStyle(state, kind, theme)`.
- [ ] `Block.tsx`: text is always ink (`#0B0F17` dark theme, `#121826` light). Fallen blocks keep full opacity, are tilted and outlined, and show a "✕" glyph; not-found shows "?" . Colour is never the only signal. The accessible label is unchanged.
- [ ] `motion.ts`: the fall no longer fades to 0.6 opacity. Keep 0.6 s duration and `prefers-reduced-motion` behaviour.
- [ ] Contrast helper `test/contrast.ts` (WCAG ratio from two hex values). New tests assert every block fill against its text colour is at least 4.5:1 in both themes, and that body, muted, accent, danger, ok and warn text pass on their surfaces.
- [ ] Update `BlockMotion.test.tsx` for the opacity change only.
- [ ] Acceptance: the old tower renders with readable text on every block; fallen blocks read clearly.

## Task 3: Home shell and tower stage (desktop)

**Files:** `web/app/page.tsx`, `web/app/globals.css`, new `web/components/SiteHeader.tsx`, `Hero.tsx`, `Stage.tsx`, `Legend.tsx`, `TallyPanel.tsx`, `ExampleTabs.tsx`, `web/lib/tally.ts`, `web/components/Tower.tsx`, `web/lib/layout.ts` (scale only), tests.

- [ ] `lib/tally.ts`: pure function from the applied graph and results to counts: sources, retracted, not found, links that can't verify, conclusions at risk. Unit tests with `fixtures.ts` graphs, including empty graphs and overrides.
- [ ] `SiteHeader`: wordmark, nav (Demo, How it works, Trust), theme toggle, "Check a paper" button. The wordmark text is one constant, so the final name is a one-line change.
- [ ] `Hero`: two-part headline ("Read the paper." sans, "Check the foundation." serif italic), one sentence, two buttons. The second button's target exists (a demo video link comes from one constant; hidden until set).
- [ ] `Stage`: grid background, serif italic row labels (conclusions, claims, sources), floating `Legend` (top left), `TallyPanel` (top right), `AdjustPanel` restyled as the bottom bar (Task 3 changes presentation only; its tests keep passing), source caption line under the stage.
- [ ] `Tower.tsx`: SVG scales to the stage with `viewBox` and `width: 100%`; labels and grid are drawn by the stage, not the SVG. Hover, click, keyboard and pull behaviour untouched.
- [ ] `ExampleTabs`: Radix Tabs. "Sample tower" and "Your paper" only; the pending tab is not rendered.
- [ ] Tests: tally, home renders headline and tally for the fixture, legend lists all five states, tabs switch the visible panel, existing `Tower.test` and `PaperView.test` pass.
- [ ] Acceptance: desktop home matches mockup board 1 in structure and spacing; no horizontal page scroll at 1440 and 1024.

## Task 4: Phone layout

**Files:** `web/lib/layout.ts`, `web/components/Tower.tsx`, `web/components/Stage.tsx`, `web/test/layout.test.ts`.

- [ ] `layoutTower` accepts `{ compact: true }`: 4 blocks per row, 82 px blocks, shorter labels, no row labels. Default output is unchanged (existing layout tests untouched).
- [ ] `Tower` picks compact below 640 px (media query hook, SSR-safe default desktop).
- [ ] Phone home: header collapses, full-width primary button, legend becomes a scrolling chip row, Ask bar pins to the bottom with safe-area padding, tally becomes one caption line.
- [ ] Tests: compact layout never overlaps blocks and keeps every node reachable (reuse the overlap assertions from `layout.test.ts`); tap targets are at least 44 px.
- [ ] Acceptance: at 390 px nothing is clipped or sideways-scrolled and block text is at least 11 px.

## Task 5: Evidence sheet

**Files:** `web/components/BlockCard.tsx` (becomes the sheet), `web/components/EdgeOverrides.tsx`, `web/components/OverrideMenu.tsx` (restyle), `web/components/ui/` (`button.tsx`, `badge.tsx`, `sheet.tsx`, `tooltip.tsx`), `web/test/BlockCard.test.tsx`, `OverrideMenu.test.tsx`.

- [ ] Hand-write `ui/button`, `ui/badge`, `ui/sheet` (Radix Dialog), `ui/tooltip` with the mockup tokens.
- [ ] `BlockCard` renders in a side sheet on desktop and a bottom sheet on phone (Radix handles focus trap, Escape and focus return). Same data and same handlers as today.
- [ ] Verdict badge (supported, partly, contradicted, can't verify) with the source after it. The verified quote sits in a quote block; source title, DOI and notice link are shown. Retracted sources get the red notice panel; "can't verify" gets the explanatory panel (copy from mockup board 4).
- [ ] Overrides: Exclude from scoring, Pin a score, Add link and Pull become full-width 44 px buttons on phone.
- [ ] Tests: sheet opens on select, closes on Escape and returns focus, retraction link opens safely (`rel`), existing override flows pass unchanged.
- [ ] Acceptance: matches board 4 and board 9; keyboard-only use works end to end.

## Task 6: Pull moment and override log

**Files:** `web/components/PaperView.tsx`, `web/components/OverrideLog.tsx`, new `web/components/WhatHappened.tsx`, `web/lib/towerState.ts` (read-only use), tests.

- [ ] `WhatHappened`: after a pull or override, a short plain sentence built from `tower.sinking` and the results: which blocks wobble, which fall, and why ("Claim C rested on Ref 3 alone, so it falls"). Pure function with unit tests; no sentence when nothing changed.
- [ ] Override log restyled as a list with "Undo last change" as a proper button; behaviour unchanged.
- [ ] Add the "what-if" line ("This is a what-if. The paper is unchanged.").
- [ ] Tests: sentence for single-support fall, multi-support wobble, undo clears it.
- [ ] Acceptance: pulling Ref 3 on the demo reproduces the three-frame story in board 3.

## Task 7: Trust page and real numbers

**Files:** new `web/app/trust/page.tsx`, `web/lib/evalSummary.ts`, `web/public/eval-summary.json` (absent until the eval has run), `web/components/HeroNumbers.tsx`, tests, README.

- [ ] `/trust`: what Claude does and never does, known limits, protections (copy from board 5, kept in sync with the real behaviour in `pipeline/README.md`), and the report download explanation.
- [ ] `evalSummary.ts` reads `public/eval-summary.json` with a strict schema (measure, numerator, denominator, strict figure, date, how measured). If the file is missing or invalid, the eval table and the hero number tiles are not rendered at all, with no placeholders in production.
- [ ] `HeroNumbers` shows tiles only for fields present in the file.
- [ ] The file is produced from `eval/results.md` numbers by hand or a small script once the owner has run the eval (owner action, listed in handoffs).
- [ ] Tests: no file renders no table and no tiles; a valid file renders figures with their dates; an invalid file is ignored.
- [ ] Acceptance: with no file, `/trust` still reads well and says nothing unmeasured.

## Task 8: Live progress and error states

**Files:** `web/components/ProgressStrip.tsx`, `web/lib/events.ts` (read only), new `web/components/ErrorBanner.tsx`, `UploadForm.tsx`, `web/app/p/[id]/page.tsx`, tests.

- [ ] `ProgressStrip` becomes the vertical step list from board 2 with plain-language copy per stage ("Read the paper", "Find claims and sources", "Check the sources", "Grade the evidence", "Score the tower"). Done, running and queued states are shown with shape as well as colour. Counts ("Found 9 sources") come from node events already received; nothing is invented.
- [ ] The existing warnings line and error message stay, restyled as banners. Messages from the server are shown verbatim as plain text (contract).
- [ ] `ErrorBanner` variants for the states in board 6: unavailable, limit reached, connection lost (keeps "Connection lost. Results so far are kept."), unreadable PDF, hidden text found. Wire each to the real condition that exists today (HTTP status and error events); do not add states with no source.
- [ ] `UploadForm` restyled as the drop zone from board 6 (file, paste text, DOI); behaviour unchanged. `/p/[id]` without an API URL shows a designed message, not a bare line.
- [ ] Tests: stage copy per status, counts derive from events, each banner appears for its condition, existing `ProgressStrip.test.tsx` updated for the new copy.
- [ ] Acceptance: a recorded event stream replayed in tests produces the board 2 progression.

## Task 9: Topple Live page (what Kishan built)

**Files:** new `web/app/live/page.tsx`, `web/components/LiveShowcase.tsx`, `web/public/live/` (copies of `screenshots/*.png`), `web/components/SiteHeader.tsx` (one nav link), `web/lib/site.ts` (credit and links), tests.

Topple Live is the Chrome extension in `extension/` (claim-level checks of selected text, highlights on the page, a mini tower per claim, the number check, demo mode) with `POST /claims/check` behind it, plus the pitch deck in `presentation/`. The page shows it next to the paper tower, so a judge sees two ways in: a finished paper, and text as you write it.

- [ ] `/live`: headline and one-line pitch; the three steps (select text, right-click or Ctrl/Cmd+Shift+Y, read the side panel); the screenshots from `screenshots/` (side panel, page highlights, pull a source, number check, empty state, light theme) with alt text; a short "what a verdict means" list in the extension's own words (supported, shaky, unsupported, couldn't verify), not the web app's.
- [ ] The number check gets its own block: a figure like "45%" that no backing abstract contains is flagged as possibly invented or misquoted.
- [ ] A "try the sample" example reusing the extension's saved sample, labelled exactly as the extension labels it (illustrative, or a saved real check). Nothing reads as a live result unless it is one.
- [ ] Install steps for the unpacked extension (it is not on the Chrome Web Store), copied from `extension/README.md` and kept in sync with it.
- [ ] A credits line naming Kishan Rishik Kota for Topple Live and the pitch deck, and a link to the deck PDF. The owner confirms spelling and handle first (see handoffs).
- [ ] Header nav gets "Topple Live"; the home page gets one link to `/live` under the demo.
- [ ] Tests: `/live` renders the steps, every screenshot has alt text and an existing file, the sample is labelled, the nav link points at `/live`; no figure on the page is missing from the repo (no invented accuracy numbers).
- [ ] Acceptance: at 390 px nothing clips or scrolls sideways; works with no API URL set (it is a static page); both themes.

## Task 10: Polish, verification and docs

- [ ] Polish whatever looks rough once the real demo paper is on the deployed site. A real paper's tower is the test: long names, many sources, the '+N more' chip, a fallen tower, an empty tower. Fix what a judge would notice first.
- [ ] Re-run the same UI pass used on the old app (Playwright with system Chrome and axe-core, desktop 1440 and phone 390, light and dark, every route including `/settings`, `/trust` and `/live`): zero axe violations, no horizontal overflow, console clean, load under 1 s locally, keyboard tab order and visible focus on every control, `prefers-reduced-motion` check. Screenshots attached to the PR.
- [ ] Contrast tests green for both themes; manual spot check that text on blocks is legible.
- [ ] Lighthouse accessibility and performance on `/` (record the scores; fix anything under 90 that is ours).
- [ ] `web/README.md`: theme, tokens, how to change the product name, how to add `eval-summary.json`.
- [ ] Final review of the whole branch with one fix wave (the usual process), then merge to master locally; owner pushes.

---

## Order and effort
1 and 2 are independent of layout and go first. 3 needs 1 and 2. 4 needs 3. 5 needs 1 and 2. 6 needs 3 and 5. 7, 8 and 9 are independent after 1 (9 is a static page and can run alongside anything). 10 last.
Rough effort: Tasks 1, 2 about half a day; 3, 4 about a day; 5, 6 about a day; 7, 8 about a day; 9 half a day. Task 9 is about half a day. If time runs short, cut in this order: Task 7 tiles, Task 6 sentence, Task 8 drop-zone restyle, and trim Task 9 to the steps, two screenshots and the credit. Never cut Tasks 2, 3 or 5.

## Risks
- **Lockfile and CI on Linux.** Adding packages previously broke CI (missing platform binaries). Task 1 regenerates the lockfile the proven way and confirms on a PR before anything else builds on it.
- **Fonts at build time.** `next/font/google` downloads at build. If CI has no network or the build is flaky, switch to `next/font/local` with committed woff2 files.
- **Tower geometry.** The real tower is 960 px wide and data-driven, unlike the fixed mockup. Scaling and the compact layout (Task 4) carry the risk; large papers with the "+N more" chip need an explicit check on desktop and phone.
- **Test churn.** Copy and structure changes touch several tests. Each task lists which ones, and none may be weakened to pass.
- **Mockup placeholders.** Board numbers marked "[EVAL %]" and "$[X.XX]" must never ship; Task 7 is built so absent data renders nothing.

## Owner handoffs
- Final product name (one constant in `SiteHeader`).
- Demo video link (hides the "Watch the demo" button until set).
- Run the eval, then supply `eval-summary.json` (or ask me to build it from `eval/results.md`).
- Replace `demo.json` with the real demo paper through `topple precompute`.
- Confirm how Kishan should be credited on `/live` (name, handle, link) and that the screenshots in `screenshots/` are the ones to show.
