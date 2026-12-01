# Topple Live (Chrome extension)

Check the claims in research text where you write it: select a paragraph on any page (a ChatGPT answer, a Google Doc, a draft), right-click, and choose **Check claims with Topple**, or press **Ctrl+Shift+Y** (**Cmd+Shift+Y** on a Mac). You can also paste text into the side panel.

Each claim also gets a mini tower: its block on top of its sources. Click a source to pull it out and see whether the claim wobbles or falls if that source failed, scored by `@topple/core`, the same engine as the web tower. Claims are highlighted on the page in their verdict's colour; click one to jump to its evidence in the side panel. Each claim gets a verdict (supported, shaky, unsupported or couldn't verify) with its sources, the deciding quote from each abstract, and whether the source was cited in your text or found by Topple. It uses the pipeline's `POST /claims/check` (see `pipeline/README.md`), so the checks are the same as for papers: registry lookups, retraction checks, verbatim-quote grading and weakest-link scoring.

## Preview

Screenshots of the built extension in Chrome. The panel shows the bundled illustrative sample (demo mode), so its papers and quotes are made up; a real check looks the same.

| Side panel | Pull a source | Highlights on the page |
| --- | --- | --- |
| <img src="screenshots/side-panel.png" width="260" alt="Side panel with three checked claims: shaky, unsupported and supported, each with a mini tower and its sources"> | <img src="screenshots/pull-a-source.png" width="260" alt="A claim card after pulling its only source: the claim block drops to 0% and the panel explains it would go from supported to unsupported"> | <img src="screenshots/page-highlights.png" width="300" alt="A chatbot answer with its claims highlighted green, amber and red, across bold, italic and link markup"> |

## Try it

```sh
npm ci                        # from the repo root
npm run build -w extension    # builds extension/dist
topple serve                  # the API, on http://localhost:8000 (needs ANTHROPIC_API_KEY)
```

In Chrome, open `chrome://extensions`, turn on **Developer mode**, click **Load unpacked** and pick `extension/dist`. To use a deployed server, or your own Anthropic or Gemini key, open the extension's **Settings**.

## Demo mode

**Try a sample** in the side panel shows a saved result from `static/sample.json` with no server, for demos that can't depend on the network. The bundled one is illustrative (its papers and quotes are invented, and the panel says so in a banner). To replace it with a real check, run a server and:

```sh
python -m topple_pipeline.live_eval --save-sample extension/static/sample.json --only ai-tutoring
npm run build -w extension
```

A real saved result is labelled "a saved real check, not a live one". Clicking **Check claims** then checks the same text live.

## How it works

| File | Role |
| --- | --- |
| `src/background.ts` | Right-click menu and shortcut; reads the selection through a content script injected on demand (`activeTab`, no standing access to sites); calls the API; keeps the current check in `chrome.storage.session`. |
| `src/content.ts` | Reads the exact selected text, so the claim positions the API returns line up with the page. |
| `src/highlight.ts` | Maps each claim's span back onto the page's text nodes and wraps it in a `<mark>` (inline styles, so the page's CSS can't clash). It never highlights inside editors (`contenteditable`, text boxes), so a Google Doc or a ChatGPT input is never changed, and does nothing if the page changed since the check. A new check clears the old marks. |
| `src/tower.ts` | The mini tower. A source the text cites is `central` (weakest link); papers Topple found are `context` (averaged). A pulled block scores 0, as in the web tower. |
| `src/sidepanel.ts`, `src/render.ts` | The side panel. Rendering is plain DOM with `textContent` only: page text, model output and abstracts are never treated as HTML. |
| `src/sample.ts` | Demo mode: loads and checks `static/sample.json`; anything not explicitly marked real is shown as illustrative. |
| `src/api.ts` | The request and a strict check of the reply's shape. |
| `src/state.ts` | One check at a time; a newer check cancels the older one. |
| `build.mjs` | esbuild bundle into `dist/`. Extensions forbid `eval`, and `@topple/core` compiles its JSON Schema with ajv at load time, so the build precompiles that check (ajv standalone mode) without changing `core-ts`. Tests fail if `eval` or `new Function` reaches the bundle, and run the bundled scoring in a sandbox with code generation disabled. |

Permissions: `localhost` is allowed by default; any other server is requested once from Settings. The visitor's key is stored only in this browser and sent only to the configured server.

## Tests

```sh
npm test -w extension
npm run typecheck -w extension
```
