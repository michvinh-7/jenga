import { describe, expect, test } from "vitest";
import { applyOverrides, computeStability, type Graph } from "@topple/core";
import { tally, tallyCaption } from "../lib/tally";
import { big, demo, emptyGraph } from "./fixtures";

const run = (g: Graph) => {
  const applied = applyOverrides(g).graph;
  return tally(applied, computeStability(g));
};

describe("tally", () => {
  test("empty graph has no counts and the caption is just sources", () => {
    const t = tally(emptyGraph(), {});
    expect(t).toEqual({ sources: 0, retracted: 0, notFound: 0, unresolved: 0, cantVerify: 0, unchecked: 0, conclusionsAtRisk: 0, conclusions: 0 });
    expect(tallyCaption(t)).toBe("0 sources");
  });

  test("demo graph", () => {
    const t = run(demo);
    expect(t.sources).toBe(2);
    expect(t.retracted).toBe(1);
    expect(t.notFound).toBe(0);
    expect(t.cantVerify).toBe(0);
    expect(t.conclusions).toBe(2);
    expect(tallyCaption(t)).toBe("2 sources, 1 retracted");
  });

  test("counts retracted, not found and citation links that can't verify", () => {
    const g = big(6, 5, 2);
    g.nodes.find((n) => n.id === "r0")!.status = "not_found";
    const t = run(g);
    expect(t.sources).toBe(6);
    expect(t.retracted).toBe(1);
    expect(t.notFound).toBe(1);
    const expected = g.edges.filter((e) => e.verdict === "cant_verify" && e.from.startsWith("r")).length;
    expect(expected).toBeGreaterThan(0);
    expect(t.cantVerify).toBe(expected);
    expect(tallyCaption(t)).toBe(`6 sources, 1 retracted, 1 not found, ${expected} links can't verify`);
  });

  test("counts sources whose lookup did not resolve, and says so in the caption", () => {
    const g = big(6, 5, 2);
    g.nodes.find((n) => n.id === "r0")!.status = "unresolved";
    g.nodes.find((n) => n.id === "r1")!.status = "unresolved";
    const t = run(g);
    expect(t.unresolved).toBe(2);
    expect(tallyCaption(t)).toContain("2 couldn't be looked up");
  });

  test("singular wording", () => {
    const t = { sources: 1, retracted: 0, notFound: 0, unresolved: 0, cantVerify: 1, unchecked: 0, conclusionsAtRisk: 0, conclusions: 1 };
    expect(tallyCaption(t)).toBe("1 source, 1 link can't verify");
  });

  test("overrides are counted from the applied graph", () => {
    const g: Graph = {
      ...demo,
      overrides: [
        { op: "set_verdict", by: "user", edge: ["ref2", "claimB"], verdict: "cant_verify" },
      ],
    };
    const t = run(g);
    expect(t.cantVerify).toBe(1);
    expect(tallyCaption(t)).toBe("2 sources, 1 retracted, 1 link can't verify");
  });

  test("conclusions at risk count wobbling and fallen conclusions out of the total", () => {
    const t = run(demo);
    const results = computeStability(demo);
    const risky = ["con1", "con2"].filter((id) => ["wobbling", "fallen"].includes(results[id].state)).length;
    expect(t.conclusionsAtRisk).toBe(risky);
    expect(t.conclusions).toBe(2);
  });
});
