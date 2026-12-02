import { expect, test, vi } from "vitest";
import type { StreamEvent } from "../lib/events";
import { createApiSource, createFixtureSource, LOST, NOT_FOUND } from "../lib/source";
import { demo } from "./fixtures";

type Route = unknown | [number, unknown];

function fakeFetch(routes: Record<string, Route>) {
  return vi.fn(async (url: string | URL | Request, init?: RequestInit) => {
    const path = new URL(String(url)).pathname;
    const key = `${init?.method ?? "GET"} ${path}`;
    if (!(key in routes)) return new Response(`no route ${key}`, { status: 404 });
    const r = routes[key];
    const [status, body] = Array.isArray(r) && typeof r[0] === "number" ? (r as [number, unknown]) : [200, r];
    return new Response(typeof body === "string" ? body : JSON.stringify(body), { status });
  }) as unknown as typeof fetch & ReturnType<typeof vi.fn>;
}

class FakeEventSource {
  static last: FakeEventSource;
  onmessage: ((m: MessageEvent) => void) | null = null;
  onerror: (() => void) | null = null;
  closed = false;
  constructor(public url: string) {
    FakeEventSource.last = this;
  }
  close() {
    this.closed = true;
  }
  emit(data: string) {
    this.onmessage?.({ data } as MessageEvent);
  }
  fail() {
    this.onerror?.();
  }
}
const ES = FakeEventSource as unknown as typeof EventSource;

test("api source posts a DOI and returns the id", async () => {
  const fetch = fakeFetch({ "POST /papers": { id: "p_1" } });
  expect(await createApiSource("https://api.test", { fetch }).upload({ doi: "10.1/x" })).toEqual({ id: "p_1" });
  expect(fetch).toHaveBeenCalledWith(
    "https://api.test/papers",
    expect.objectContaining({ body: JSON.stringify({ doi: "10.1/x" }), headers: { "Content-Type": "application/json" } }),
  );
});

test("pasted text posts JSON and a trailing slash is stripped", async () => {
  const fetch = fakeFetch({ "POST /papers": { id: "p_2" } });
  await createApiSource("https://api.test/", { fetch }).upload({ text: "hello" });
  expect(fetch).toHaveBeenCalledWith("https://api.test/papers", expect.objectContaining({ body: JSON.stringify({ text: "hello" }) }));
});

test("file upload uses FormData with no manual content type", async () => {
  const fetch = fakeFetch({ "POST /papers": { id: "p_3" } });
  const file = new File(["%PDF"], "a.pdf", { type: "application/pdf" });
  await createApiSource("https://api.test", { fetch }).upload({ file });
  const init = fetch.mock.calls[0][1] as RequestInit;
  expect(init.body).toBeInstanceOf(FormData);
  expect((init.body as FormData).get("file")).toBeInstanceOf(File);
  expect(init.headers).toBeUndefined();
});

test("upload requires exactly one input", async () => {
  const src = createApiSource("https://api.test", { fetch: fakeFetch({}) });
  await expect(src.upload({})).rejects.toThrow(/exactly one/);
  await expect(src.upload({ doi: "a", text: "b" })).rejects.toThrow(/exactly one/);
});

test("persist maps pull, restore and apply", async () => {
  const fetch = fakeFetch({ "POST /papers/p_1/pull": {}, "POST /papers/p_1/override": {} });
  const src = createApiSource("https://api.test", { fetch });
  await src.persist("p_1", { type: "pull", id: "ref2" });
  expect(fetch).toHaveBeenLastCalledWith("https://api.test/papers/p_1/pull", expect.objectContaining({ method: "POST", body: JSON.stringify({ node: "ref2", pulled: true }) }));
  await src.persist("p_1", { type: "restore", id: "ref2" });
  expect(fetch).toHaveBeenLastCalledWith("https://api.test/papers/p_1/pull", expect.objectContaining({ body: JSON.stringify({ node: "ref2", pulled: false }) }));
  const ops = [{ op: "pin", by: "user", node: "ref3", value: 1, reason: "wrong notice" }] as const;
  await src.persist("p_1", { type: "apply", ops: [...ops] });
  expect(fetch).toHaveBeenLastCalledWith("https://api.test/papers/p_1/override", expect.objectContaining({ body: JSON.stringify({ ops }) }));
  await src.persist("p_1", { type: "load", graph: demo });
  expect(fetch).toHaveBeenCalledTimes(3);
});

test("persist maps undo to PUT /overrides with the full list after the undo", async () => {
  const fetch = fakeFetch({ "PUT /papers/p_1/overrides": {} });
  const src = createApiSource("https://api.test", { fetch });
  const pin = { op: "pin", by: "user", node: "ref3", value: 1, reason: "wrong notice" } as const;
  const exclude = { op: "exclude", by: "user", node: "con1" } as const;
  const before = { ...demo, overrides: [pin, exclude] };
  await src.persist("p_1", { type: "undo" }, before);
  expect(fetch).toHaveBeenLastCalledWith(
    "https://api.test/papers/p_1/overrides",
    expect.objectContaining({ method: "PUT", body: JSON.stringify({ overrides: [pin] }), headers: { "Content-Type": "application/json" } }),
  );
});

test("server error message surfaces", async () => {
  await expect(
    createApiSource("https://api.test", { fetch: fakeFetch({ "POST /papers": [413, { detail: "Paper has more than 60 references" }] }) }).upload({ doi: "x" }),
  ).rejects.toThrow("more than 60 references");
  await expect(createApiSource("https://api.test", { fetch: fakeFetch({ "POST /papers": [500, "boom"] }) }).upload({ doi: "x" })).rejects.toThrow("boom");
  await expect(createApiSource("https://api.test", { fetch: fakeFetch({ "POST /papers": [502, ""] }) }).upload({ doi: "x" })).rejects.toThrow("HTTP 502");
});

test("getGraph validates the returned graph", async () => {
  const ok = createApiSource("https://api.test", { fetch: fakeFetch({ "GET /papers/p_1/graph": demo }) });
  expect((await ok.getGraph("p_1")).nodes).toHaveLength(demo.nodes.length);
  const bad = createApiSource("https://api.test", { fetch: fakeFetch({ "GET /papers/p_1/graph": { nodes: 1 } }) });
  await expect(bad.getGraph("p_1")).rejects.toThrow();
});

test("report url", () => {
  expect(createApiSource("https://api.test/").reportUrl("p_1", "md")).toBe("https://api.test/papers/p_1/report?format=md");
});

test("fixture source rejects uploads", async () => {
  await expect(createFixtureSource({}).upload({ doi: "x" })).rejects.toThrow("Uploads need the pipeline API");
});

test("fixture source serves graphs and emits one graph event", async () => {
  const src = createFixtureSource({ demo });
  expect(await src.getGraph("demo")).toBe(demo);
  await expect(src.getGraph("nope")).rejects.toThrow("Paper not found");
  expect(src.reportUrl("demo", "md")).toBeNull();
  await expect(src.persist("demo", { type: "pull", id: "ref2" })).resolves.toBeUndefined();
  const got: StreamEvent[] = [];
  src.subscribe("demo", (e) => got.push(e));
  expect(got).toEqual([]);
  await Promise.resolve();
  expect(got).toEqual([{ type: "graph", graph: demo }]);
});

test("subscribe parses events, closes after graph, ignores later noise", () => {
  const got: StreamEvent[] = [];
  createApiSource("https://api.test", { EventSource: ES }).subscribe("p_1", (e) => got.push(e));
  const es = FakeEventSource.last;
  expect(es.url).toBe("https://api.test/papers/p_1/events");
  es.emit(JSON.stringify({ type: "stage", stage: "parse", status: "start" }));
  es.emit(JSON.stringify({ type: "graph", graph: demo }));
  expect(es.closed).toBe(true);
  es.fail();
  expect(got.map((e) => e.type)).toEqual(["stage", "graph"]);
});

test("dropped connection emits one error and closes", async () => {
  const got: StreamEvent[] = [];
  const fetch = vi.fn().mockResolvedValue(new Response("{}", { status: 200 }));
  createApiSource("https://api.test", { EventSource: ES, fetch }).subscribe("p_1", (e) => got.push(e));
  const es = FakeEventSource.last;
  es.fail();
  es.fail();
  await vi.waitFor(() => expect(got).toHaveLength(1));
  expect(got).toEqual([{ type: "error", message: LOST }]);
  expect(es.closed).toBe(true);
  expect(fetch).toHaveBeenCalledTimes(1);
});

test("a stream that fails because the paper doesn't exist says so, not 'connection lost'", async () => {
  const got: StreamEvent[] = [];
  const fetch = vi.fn().mockResolvedValue(new Response('{"detail":"Paper not found"}', { status: 404 }));
  createApiSource("https://api.test", { EventSource: ES, fetch }).subscribe("demo", (e) => got.push(e));
  FakeEventSource.last.fail();
  await vi.waitFor(() => expect(got).toHaveLength(1));
  expect(got).toEqual([{ type: "error", message: NOT_FOUND }]);
  expect(fetch).toHaveBeenCalledWith("https://api.test/papers/demo/graph");
});

test("if the server can't be reached at all it is still 'connection lost'", async () => {
  const got: StreamEvent[] = [];
  const fetch = vi.fn().mockRejectedValue(new TypeError("network"));
  createApiSource("https://api.test", { EventSource: ES, fetch }).subscribe("p_1", (e) => got.push(e));
  FakeEventSource.last.fail();
  await vi.waitFor(() => expect(got).toEqual([{ type: "error", message: LOST }]));
});

test("unsubscribing before the check comes back stays silent", async () => {
  const got: StreamEvent[] = [];
  const fetch = vi.fn().mockResolvedValue(new Response("{}", { status: 404 }));
  const stop = createApiSource("https://api.test", { EventSource: ES, fetch }).subscribe("p_1", (e) => got.push(e));
  FakeEventSource.last.fail();
  stop();
  await new Promise((r) => setTimeout(r, 20));
  expect(got).toEqual([]);
});

test("unparseable data becomes a warning, not a throw, and the stream stays open", () => {
  const got: StreamEvent[] = [];
  createApiSource("https://api.test", { EventSource: ES }).subscribe("p_1", (e) => got.push(e));
  expect(() => FakeEventSource.last.emit("{not json")).not.toThrow();
  expect(got).toEqual([{ type: "warning", message: "Received an unreadable update from the server" }]);
  expect(FakeEventSource.last.closed).toBe(false);
  FakeEventSource.last.emit(JSON.stringify({ type: "graph", graph: demo }));
  expect(got.map((e) => e.type)).toEqual(["warning", "graph"]);
});

test("a server error event is terminal: forwarded, closed, no connection-lost after it", () => {
  const got: StreamEvent[] = [];
  createApiSource("https://api.test", { EventSource: ES }).subscribe("p_1", (e) => got.push(e));
  const es = FakeEventSource.last;
  es.emit(JSON.stringify({ type: "error", stage: "resolve", message: "Crossref timed out" }));
  expect(es.closed).toBe(true);
  es.fail();
  expect(got).toEqual([{ type: "error", stage: "resolve", message: "Crossref timed out" }]);
});

test("a malformed event with a valid type becomes a warning without throwing", () => {
  const got: StreamEvent[] = [];
  createApiSource("https://api.test", { EventSource: ES }).subscribe("p_1", (e) => got.push(e));
  expect(() => FakeEventSource.last.emit('{"type":"node"}')).not.toThrow();
  expect(got).toEqual([{ type: "warning", message: "Received a malformed event from the pipeline" }]);
  expect(FakeEventSource.last.closed).toBe(false);
});

test("an invalid final graph becomes a score-stage error and is not forwarded", () => {
  const got: StreamEvent[] = [];
  createApiSource("https://api.test", { EventSource: ES }).subscribe("p_1", (e) => got.push(e));
  FakeEventSource.last.emit(JSON.stringify({ type: "graph", graph: { nodes: 1 } }));
  expect(got).toHaveLength(1);
  expect(got[0]).toMatchObject({ type: "error", stage: "score" });
  expect((got[0] as { message: string }).message).toMatch(/^The pipeline sent an invalid graph: /);
  expect(FakeEventSource.last.closed).toBe(true);
});

test("unsubscribe closes the stream", () => {
  const off = createApiSource("https://api.test", { EventSource: ES }).subscribe("p_1", () => {});
  off();
  expect(FakeEventSource.last.closed).toBe(true);
});
