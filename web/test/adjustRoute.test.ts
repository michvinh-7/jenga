import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { ADJUST_MAX_BODY, clientIp, createAdjustHandler, dailyLimitFrom } from "../lib/adjustRoute";
import { ADJUST_DAILY_LIMIT, AdjustLimiter } from "../lib/adjust";
import { big, demo } from "./fixtures";

const KEY = "sk-secret-123";
const goodOps = [{ op: "set_role", by: "user", edge: ["ref3", "claimB"], role: "central" }];
const upstream = (ops: unknown, status = 200) =>
  vi.fn(async (_u: unknown, _i?: unknown) =>
    new Response(
      JSON.stringify({ stop_reason: "tool_use", content: [{ type: "tool_use", name: "propose_patch", input: { ops, note: "n" } }] }),
      { status },
    ),
  );
const post = (h: (r: Request) => Promise<Response>, body: unknown, ip = "1.1.1.1") =>
  h(
    new Request("http://x/api/adjust", {
      method: "POST",
      headers: { "x-forwarded-for": ip },
      body: typeof body === "string" ? body : JSON.stringify(body),
    }),
  );
const ok = { paperId: "p1", graph: demo, instruction: "ref3 is background" };

let logged: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  logged = vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => logged.mockRestore());

describe("/api/adjust", () => {
  test("503 without key, without reading the body", async () => {
    const f = upstream(goodOps);
    const h = createAdjustHandler({ fetch: f as any, env: {} });
    const req = new Request("http://x", { method: "POST", body: "{}" });
    const text = vi.spyOn(req, "text");
    const res = await h(req);
    expect(res.status).toBe(503);
    expect(await res.json()).toEqual({ error: "Adjust is not configured" });
    expect(text).not.toHaveBeenCalled();
    expect(req.bodyUsed).toBe(false);
    expect(f).not.toHaveBeenCalled();
  });

  test("400s: long instruction, empty, bad json, wrong shape, bad graph, too large", async () => {
    const f = upstream(goodOps);
    const h = createAdjustHandler({ fetch: f as any, env: { ANTHROPIC_API_KEY: KEY } });
    expect((await post(h, { ...ok, instruction: "x".repeat(1001) })).status).toBe(400);
    expect((await post(h, { ...ok, instruction: "   " })).status).toBe(400);
    expect((await post(h, "not json")).status).toBe(400);
    expect((await post(h, { paperId: 3 })).status).toBe(400);
    expect((await post(h, { ...ok, graph: { nodes: [] } })).status).toBe(400);
    const big = await post(h, { ...ok, instruction: "x".repeat(600_000) });
    expect(big.status).toBe(400);
    expect(f).not.toHaveBeenCalled();
  });

  test("429 after 10 valid requests; invalid ones don't count", async () => {
    const f = upstream(goodOps);
    const h = createAdjustHandler({ fetch: f as any, env: { ANTHROPIC_API_KEY: KEY }, limiter: new AdjustLimiter() });
    for (let i = 0; i < 5; i++) await post(h, { ...ok, instruction: "" });
    for (let i = 0; i < 10; i++) expect((await post(h, ok)).status).toBe(200);
    const res = await post(h, ok);
    expect(res.status).toBe(429);
    expect(await res.json()).toEqual({ error: "Adjust limit reached for this paper" });
    expect((await post(h, { ...ok, paperId: "other" })).status).toBe(200);
  });

  test("two visitors on the same paper each get their own 10", async () => {
    const h = createAdjustHandler({ fetch: upstream(goodOps) as any, env: { ANTHROPIC_API_KEY: KEY } });
    const demoPaper = { ...ok, paperId: "mock" };
    for (let i = 0; i < 10; i++) expect((await post(h, demoPaper, "10.0.0.1")).status).toBe(200);
    expect((await post(h, demoPaper, "10.0.0.1")).status).toBe(429);
    for (let i = 0; i < 10; i++) expect((await post(h, demoPaper, "10.0.0.2")).status).toBe(200);
    expect((await post(h, demoPaper, "10.0.0.2")).status).toBe(429);
  });

  test("rotating paper ids is capped at 20 per IP per hour", async () => {
    const f = upstream(goodOps);
    const h = createAdjustHandler({ fetch: f as any, env: { ANTHROPIC_API_KEY: KEY } });
    for (let i = 0; i < 20; i++) expect((await post(h, { ...ok, paperId: `p${i}` })).status).toBe(200);
    const res = await post(h, { ...ok, paperId: "p-new" });
    expect(res.status).toBe(429);
    expect((await res.json()).error).toMatch(/hour/);
    expect((await post(h, { ...ok, paperId: "p-new" }, "2.2.2.2")).status).toBe(200);
    expect(f).toHaveBeenCalledTimes(21);
  });

  test("global daily limit comes from ADJUST_DAILY_LIMIT", async () => {
    const f = upstream(goodOps);
    const h = createAdjustHandler({ fetch: f as any, env: { ANTHROPIC_API_KEY: KEY, ADJUST_DAILY_LIMIT: "3" } });
    for (let i = 0; i < 3; i++) expect((await post(h, { ...ok, paperId: `p${i}` }, `9.9.9.${i}`)).status).toBe(200);
    const res = await post(h, ok, "9.9.9.9");
    expect(res.status).toBe(429);
    expect((await res.json()).error).toMatch(/today/);
    expect(f).toHaveBeenCalledTimes(3);
  });

  test("paperId must be 1 to 128 characters", async () => {
    const f = upstream(goodOps);
    const h = createAdjustHandler({ fetch: f as any, env: { ANTHROPIC_API_KEY: KEY } });
    expect((await post(h, { ...ok, paperId: "" })).status).toBe(400);
    expect((await post(h, { ...ok, paperId: "x".repeat(129) })).status).toBe(400);
    expect((await post(h, { ...ok, paperId: "x".repeat(128) })).status).toBe(200);
    expect(f).toHaveBeenCalledTimes(1);
  });

  test("body cap is 128 KB and at least twice a 60-ref paper with a full instruction", () => {
    expect(ADJUST_MAX_BODY).toBe(128 * 1024);
    const body = JSON.stringify({ paperId: "p_1234567890", graph: big(60, 120, 10), instruction: "x".repeat(1000) });
    expect(ADJUST_MAX_BODY).toBeGreaterThanOrEqual(2 * new TextEncoder().encode(body).length);
  });

  test("an oversized body without content-length is cut off while reading", async () => {
    const f = upstream(goodOps);
    const h = createAdjustHandler({ fetch: f as any, env: { ANTHROPIC_API_KEY: KEY } });
    let pulled = 0;
    const cancel = vi.fn();
    const chunk = new Uint8Array(16 * 1024).fill(32);
    const stream = new ReadableStream<Uint8Array>({
      pull(c) {
        pulled++;
        c.enqueue(chunk);
      },
      cancel,
    });
    const req = new Request("http://x/api/adjust", { method: "POST", body: stream, duplex: "half" } as RequestInit);
    expect(req.headers.get("content-length")).toBeNull();
    const res = await h(req);
    expect(res.status).toBe(400);
    expect(await res.json()).toEqual({ error: "Request too large" });
    expect(cancel).toHaveBeenCalled();
    expect(pulled * chunk.length).toBeLessThan(ADJUST_MAX_BODY + 4 * chunk.length);
    expect(f).not.toHaveBeenCalled();
  });

  test("a body just over 128 KB is refused", async () => {
    const f = upstream(goodOps);
    const h = createAdjustHandler({ fetch: f as any, env: { ANTHROPIC_API_KEY: KEY } });
    expect((await post(h, { ...ok, instruction: "x".repeat(ADJUST_MAX_BODY) })).status).toBe(400);
    expect(f).not.toHaveBeenCalled();
  });

  test("200 with ops forced to claude; request carries headers and fallbacks", async () => {
    const f = upstream(goodOps);
    const h = createAdjustHandler({ fetch: f as any, env: { ANTHROPIC_API_KEY: KEY } });
    const res = await post(h, ok);
    expect(res.status).toBe(200);
    const body = await res.json();
    expect(body.note).toBe("n");
    expect(body.ops[0].by).toBe("claude");
    const [url, init] = f.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("https://api.anthropic.com/v1/messages");
    expect(init.headers).toMatchObject({
      "x-api-key": KEY,
      "anthropic-version": "2023-06-01",
      "anthropic-beta": "server-side-fallback-2026-07-01",
      "content-type": "application/json",
    });
    expect(JSON.parse(init.body as string).fallbacks).toBe("default");
    expect(logged).not.toHaveBeenCalled();
  });

  test("502 on upstream failure without leaking the key; logs status and request-id only", async () => {
    const f = vi.fn(
      async (_u: unknown, _i?: unknown) =>
        new Response(`bad key ${KEY}`, { status: 500, headers: { "request-id": "req_abc123" } }),
    );
    const h = createAdjustHandler({ fetch: f as any, env: { ANTHROPIC_API_KEY: KEY } });
    const res = await post(h, ok);
    expect(res.status).toBe(502);
    const text = await res.text();
    expect(text).not.toContain(KEY);
    expect(JSON.parse(text).error).toBe("Claude request failed (500)");
    expect(logged).toHaveBeenCalledTimes(1);
    const line = logged.mock.calls[0].map(String).join(" ");
    expect(line).toContain("500");
    expect(line).toContain("req_abc123");
    expect(line).not.toContain(KEY);
    expect(line).not.toContain("bad key");
  });

  test("502 when fetch throws; logs the error type only", async () => {
    const f = vi.fn(async () => {
      throw new TypeError(`boom ${KEY}`);
    });
    const h = createAdjustHandler({ fetch: f as any, env: { ANTHROPIC_API_KEY: KEY } });
    const res = await post(h, ok);
    expect(res.status).toBe(502);
    expect(await res.text()).not.toContain(KEY);
    expect(logged).toHaveBeenCalledTimes(1);
    const line = logged.mock.calls[0].map(String).join(" ");
    expect(line).toContain("TypeError");
    expect(line).not.toContain(KEY);
    expect(line).not.toContain("boom");
  });

  test("504 when Claude takes longer than the timeout; the request is aborted", async () => {
    let signal: AbortSignal | undefined;
    const f = vi.fn(
      (_u: unknown, init?: RequestInit) =>
        new Promise<Response>((_resolve, reject) => {
          signal = init?.signal ?? undefined;
          signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
        }),
    );
    const h = createAdjustHandler({ fetch: f as any, env: { ANTHROPIC_API_KEY: KEY }, timeoutMs: 20 });
    const res = await post(h, ok);
    expect(res.status).toBe(504);
    expect(await res.json()).toEqual({ error: "Claude took too long" });
    expect(signal?.aborted).toBe(true);
    expect(logged).toHaveBeenCalledTimes(1);
  });

  test("422 on a hostile patch", async () => {
    const h = createAdjustHandler({ fetch: upstream([{ op: "exclude", node: "nope" }]) as any, env: { ANTHROPIC_API_KEY: KEY } });
    const res = await post(h, ok);
    expect(res.status).toBe(422);
    expect((await res.json()).error).toMatch(/nope/);
  });
});

describe("limit helpers", () => {
  test("client IP: first x-forwarded-for entry, else x-real-ip, else unknown", () => {
    const req = (h: Record<string, string>) => new Request("http://x", { headers: h });
    expect(clientIp(req({ "x-forwarded-for": " 203.0.113.5 , 10.0.0.1" }))).toBe("203.0.113.5");
    expect(clientIp(req({ "x-real-ip": "198.51.100.7" }))).toBe("198.51.100.7");
    expect(clientIp(req({}))).toBe("unknown");
  });

  test("daily limit: default 200, overridable, junk falls back", () => {
    expect(ADJUST_DAILY_LIMIT).toBe(200);
    expect(dailyLimitFrom({})).toBe(200);
    expect(dailyLimitFrom({ ADJUST_DAILY_LIMIT: "50" })).toBe(50);
    expect(dailyLimitFrom({ ADJUST_DAILY_LIMIT: "lots" })).toBe(200);
    expect(dailyLimitFrom({ ADJUST_DAILY_LIMIT: "-1" })).toBe(200);
  });
});
