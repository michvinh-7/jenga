# Pipeline event stream

The pipeline (FastAPI) reports progress to the web UI as a Server-Sent Events stream at
`GET /papers/{id}/events`. The UI (`web/lib/events.ts`, `web/lib/source.ts`) consumes exactly this.

## Framing

- `Content-Type: text/event-stream`. Each event is one SSE message: `data: <json>\n\n`.
- The JSON is a single line (no embedded newlines) and one event per message. No `event:` or `id:` fields are used.
- **Keep-alive:** while a run is in progress the server sends an SSE comment line `: ping` (followed by a blank
  line) at least every 15 s, so proxies don't drop an idle stream. Clients ignore comment lines.
- The client does not auto-reconnect: it ignores any `retry:` field and closes the connection on the first
  connection error. If the connection drops before a `graph` event, the UI shows
  "Connection lost — results so far are kept" and keeps the partial tower.

## Event types

```ts
type Stage = "parse" | "extract" | "resolve" | "check" | "grade" | "score";
type PipelineEvent =
  | { type: "stage"; stage: Stage; status: "start" | "done" }
  | { type: "node"; node: GraphNode }
  | { type: "edge"; edge: Edge }
  | { type: "graph"; graph: Graph }
  | { type: "error"; stage?: Stage; message: string };
```

`GraphNode`, `Edge` and `Graph` are the shapes in `contract/graph.schema.json`.

### Stage order

`parse`, `extract`, `resolve`, `check`, `grade`, `score`. A stage emits `start` then `done`. Stages run in this
order; the UI marks `start` as running and `done` as done.

### Nodes and edges

- `node` adds a node, or replaces the node with the same `id`.
- `edge` adds an edge, or replaces the edge with the same `(from, to)` pair.
- **The pipeline must emit a node before any edge that references it.** The UI validates the graph after each
  event (`validateGraph`); an event whose result is invalid (for example an edge whose endpoint is not yet
  known, or a citation node without `status`) is dropped, not queued, and counted as a warning (see below).
  Emit complete, schema-valid nodes (a citation node needs `status`; an edge from a citation needs `verdict`).

### Errors

- `error` carries a human-readable `message`. With `stage`, that stage is marked failed. Without `stage`, the UI
  marks the currently running stage (else the first stage not done) as failed.
- The message is shown verbatim as plain text. The server closes the stream after an `error` event, and clients
  treat `error` as terminal: they close the connection and do not report a lost connection afterwards. Results
  streamed so far stay on screen.
- The first error is kept and later ones don't replace it. Only terminal errors count: a server `error` event,
  a lost connection, and an invalid final `graph` (which fails the `score` stage and is not applied).

### Warnings (client-side)

- An update the client can't use is a **warning**, not an error: data that isn't JSON, a malformed event (an
  unknown `type`, or a known `type` with a missing or wrongly typed payload), and a `node`/`edge` event dropped
  because the graph it would produce fails validation.
- Warnings never fail a stage, never end the stream, and never hide a later server `error`. The UI counts them
  and shows "N pipeline update(s) couldn't be read" under the progress strip.
- `warning` is not a wire event; the server never sends it.

### Final graph

- `graph` carries the complete, authoritative `Graph` (including `overrides` and `pulled`). It replaces everything
  the client built from `node`/`edge` events, marks every stage that did not fail as done, and **ends the stream**:
  the client closes the connection after it. Send it last on success.
- Connecting to a paper that already finished yields a single `graph` event and then the stream ends.
- Connecting to a paper that failed earlier should yield an `error` event.

## Example stream

Built from the demo graph (`web/public/papers/demo.json`); `graph` payload abbreviated here, in a real stream it is
the whole graph on one line.

```
data: {"type":"stage","stage":"parse","status":"start"}

data: {"type":"stage","stage":"parse","status":"done"}

data: {"type":"stage","stage":"extract","status":"start"}

data: {"type":"node","node":{"id":"claimB","layer":"claim","text":"Claim B","page":1,"kind":"cited"}}

data: {"type":"node","node":{"id":"claimC","layer":"claim","text":"Claim C","page":2,"kind":"cited"}}

data: {"type":"node","node":{"id":"con1","layer":"conclusion","text":"Conclusion 1"}}

data: {"type":"node","node":{"id":"con2","layer":"conclusion","text":"Conclusion 2"}}

data: {"type":"edge","edge":{"from":"claimB","to":"con1","role":"central"}}

data: {"type":"edge","edge":{"from":"claimC","to":"con2","role":"central"}}

data: {"type":"stage","stage":"extract","status":"done"}

data: {"type":"stage","stage":"resolve","status":"start"}

data: {"type":"node","node":{"id":"ref2","layer":"citation","label":"Ref 2","status":"ok"}}

data: {"type":"node","node":{"id":"ref3","layer":"citation","label":"Ref 3","status":"retracted"}}

data: {"type":"stage","stage":"resolve","status":"done"}

data: {"type":"stage","stage":"check","status":"start"}

data: {"type":"edge","edge":{"from":"ref2","to":"claimB","role":"central","verdict":"supported"}}

data: {"type":"edge","edge":{"from":"ref3","to":"claimB","role":"context","verdict":"supported"}}

data: {"type":"edge","edge":{"from":"ref3","to":"claimC","role":"central","verdict":"supported"}}

data: {"type":"stage","stage":"check","status":"done"}

data: {"type":"stage","stage":"grade","status":"start"}

data: {"type":"stage","stage":"grade","status":"done"}

data: {"type":"stage","stage":"score","status":"start"}

data: {"type":"stage","stage":"score","status":"done"}

data: {"type":"graph","graph":{"paper":{"id":"mock","title":"Sample tower (demo)"},"integrity":{"hidden_text":[],"status":"clean"},"nodes":[...],"edges":[...]}}

```

A failing run instead ends with, for example:

```
data: {"type":"error","stage":"resolve","message":"Crossref timed out"}

```

## Related endpoints the UI calls

- `POST /papers` with multipart field `file` (PDF, at most 20 MB), or JSON `{"text": "..."}`, or JSON `{"doi": "..."}`
  (exactly one) returns `{"id": "..."}`.
- `GET /papers/{id}/graph` returns the full `Graph`.
- `POST /papers/{id}/pull` with `{"node": "<id>", "pulled": true|false}`.
- `POST /papers/{id}/override` with `{"ops": [Override, ...]}` appends ops to the paper's override list.
- `PUT /papers/{id}/overrides` with `{"overrides": [Override, ...]}` replaces the paper's whole override list
  (in order). The UI sends it for "Undo last change", with the full list after the undo (possibly `[]`).
  **The pipeline lane must implement it alongside `POST /override`.** Validate it like `POST /override`
  (every op must apply to the graph) and answer non-2xx with `{"detail": ...}` otherwise.
- `GET /papers/{id}/report?format=md|pdf`.
- Non-2xx responses should carry a JSON body `{"detail": "<message>"}`; the UI shows that message (falling back to
  an `error` field, the response text, then `HTTP <status>`).
