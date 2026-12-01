// @vitest-environment jsdom
import { readFile } from "node:fs/promises";
import path from "node:path";

import { describe, expect, it } from "vitest";

import { renderState } from "../src/render";
import { loadSample, parseSample } from "../src/sample";
import { towerView } from "../src/tower";

const SAMPLE = path.resolve(__dirname, "../static/sample.json");
const bundled = async () => parseSample(JSON.parse(await readFile(SAMPLE, "utf8")));

describe("bundled sample", () => {
  it("is a valid response whose spans point at its claims", async () => {
    const s = await bundled();
    expect(s.result.claims.length).toBeGreaterThan(0);
    for (const c of s.result.claims) expect(s.text.slice(...c.span!)).toBe(c.text);
  });

  it("re-scores to exactly its stored verdicts with the real engine", async () => {
    for (const c of (await bundled()).result.claims) {
      const v = towerView(c, new Set());
      expect([v.claim.verdict, v.claim.state]).toEqual([c.verdict, c.state]);
      expect(v.claim.score).toBeCloseTo(c.score!);
    }
  });

  it("is shown with a banner saying it isn't real, while it is illustrative", async () => {
    const s = await bundled();
    const root = document.createElement("main");
    renderState(root, { status: "done", text: s.text, tabId: null, runId: -1, result: s.result,
      demo: { illustrative: s.illustrative, note: s.note } });
    if (s.illustrative) expect(root.querySelector(".notice.demo.illustrative")?.textContent).toContain("not real");
    else expect(root.querySelector(".notice.demo")?.textContent).toContain("saved real check");
    expect(root.querySelectorAll("article.claim")).toHaveLength(s.result.claims.length);
  });
});

describe("parseSample", () => {
  it("treats a sample as illustrative unless it says it is real", () => {
    expect(parseSample({ text: "t", result: { claims: [] } }).illustrative).toBe(true);
    expect(parseSample({ text: "t", result: { claims: [] }, illustrative: false }).illustrative).toBe(false);
  });

  it("refuses unreadable samples", async () => {
    expect(() => parseSample({ result: { claims: [] } })).toThrow("unreadable");
    expect(() => parseSample({ text: "t", result: { claims: [{}] } })).toThrow();
    await expect(loadSample(async () => new Response("", { status: 404 }))).rejects.toThrow("missing");
  });
});
