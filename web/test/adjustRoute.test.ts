import { describe, expect, test, vi } from "vitest";
import { createAdjustHandler } from "../lib/adjustRoute";
import { AdjustLimiter } from "../lib/adjust";
import { demo } from "./fixtures";

const KEY = "sk-secret-123";
const goodOps = [{ op: "set_role", by: "user", edge: ["ref3", "claimB"], role: "central" }];
const upstream = (ops: unknown, status = 200) =>
  vi.fn(async (_u: unknown, _i?: unknown) =>
    new Response(
      JSON.stringify({ stop_reason: "tool_use", content: [{ type: "tool_use", name: "propose_patch", input: { ops, note: "n" } }] }),
      { status },
    ),
  );
const post = (h: (r: Request) => Promise<Response>, body: unknown) =>
  h(new Request("http://x/api/adjust", { method: "POST", body: typeof body === "string" ? body : JSON.stringify(body) }));
const ok = { paperId: "p1", graph: demo, instruction: "ref3 is background" };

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
  });

  test("502 on upstream failure without leaking the key", async () => {
    const f = vi.fn(async (_u: unknown, _i?: unknown) => new Response(`bad key ${KEY}`, { status: 500 }));
    const h = createAdjustHandler({ fetch: f as any, env: { ANTHROPIC_API_KEY: KEY } });
    const res = await post(h, ok);
    expect(res.status).toBe(502);
    const text = await res.text();
    expect(text).not.toContain(KEY);
    expect(JSON.parse(text).error).toBe("Claude request failed (500)");
  });

  test("502 when fetch throws", async () => {
    const f = vi.fn(async () => {
      throw new Error(`boom ${KEY}`);
    });
    const h = createAdjustHandler({ fetch: f as any, env: { ANTHROPIC_API_KEY: KEY } });
    const res = await post(h, ok);
    expect(res.status).toBe(502);
    expect(await res.text()).not.toContain(KEY);
  });

  test("422 on a hostile patch", async () => {
    const h = createAdjustHandler({ fetch: upstream([{ op: "exclude", node: "nope" }]) as any, env: { ANTHROPIC_API_KEY: KEY } });
    const res = await post(h, ok);
    expect(res.status).toBe(422);
    expect((await res.json()).error).toMatch(/nope/);
  });
});
