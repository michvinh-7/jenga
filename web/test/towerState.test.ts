import { expect, test } from "vitest";
import { initTower, previewOps, towerReducer, withoutLastOverride } from "../lib/towerState";
import { big, demo } from "./fixtures";

const badPin = { op: "pin", by: "user", node: "ref3", value: 2, reason: "x" } as const;

test("demo.json loads and scores", () => {
  const s = initTower(demo);
  expect(s.results.con2.state).toBe("fallen");
  expect(s.results.claimB.score).toBeCloseTo(0.6, 9);
});

test("pull then restore round-trips", () => {
  let s = initTower(demo);
  s = towerReducer(s, { type: "pull", id: "ref2" });
  expect(s.results.claimB.state).toBe("fallen");
  s = towerReducer(s, { type: "restore", id: "ref2" });
  expect(s.results.claimB.score).toBeCloseTo(0.6, 9);
});

test("apply appends ops and rescores", () => {
  const s = towerReducer(initTower(demo), { type: "apply", ops: [{ op: "pin", by: "user", node: "ref3", value: 1, reason: "wrong notice" }] });
  expect(s.graph.overrides).toHaveLength(1);
  expect(s.results.con2.state).toBe("stable");
});

test("bad op keeps state and sets error", () => {
  const s0 = initTower(demo);
  const s = towerReducer(s0, { type: "apply", ops: [badPin] });
  expect(s.graph).toBe(s0.graph);
  expect(s.error).toMatch(/pin/);
});

test("a successful action clears the error", () => {
  const bad = towerReducer(initTower(demo), { type: "apply", ops: [badPin] });
  expect(bad.error).not.toBeNull();
  expect(towerReducer(bad, { type: "pull", id: "ref2" }).error).toBeNull();
});

test("load replaces the graph", () => {
  const g = big(3, 4, 2);
  const s = towerReducer(initTower(demo), { type: "load", graph: g });
  expect(s.graph).toBe(g);
  expect(s.results.k0).toBeDefined();
});

test("previewOps lists changed ids", () => {
  expect(previewOps(initTower(demo), [{ op: "pin", by: "claude", node: "ref3", value: 1, reason: "r" }]).changed).toEqual(["claimB", "claimC", "con1", "con2", "ref3"]);
});

test("undo drops the last override and rescores", () => {
  const pin = { op: "pin", by: "user", node: "ref3", value: 1, reason: "wrong notice" } as const;
  const exclude = { op: "exclude", by: "user", node: "con1" } as const;
  let s = towerReducer(initTower(demo), { type: "apply", ops: [pin, exclude] });
  expect(s.results.con1.state).toBe("excluded");
  s = towerReducer(s, { type: "undo" });
  expect(s.graph.overrides).toEqual([pin]);
  expect(s.results.con1.state).not.toBe("excluded");
  expect(s.results.con2.state).toBe("stable");
  s = towerReducer(s, { type: "undo" });
  expect(s.graph.overrides).toEqual([]);
  expect(s.results.con2.state).toBe("fallen");
});

test("undo with no overrides changes nothing", () => {
  const s0 = initTower(demo);
  const s = towerReducer(s0, { type: "undo" });
  expect(s.graph.overrides ?? []).toEqual([]);
  expect(s.error).toBeNull();
  expect(withoutLastOverride(s0.graph)).toEqual([]);
});

test("pull on 60-ref paper recomputes under 50 ms", () => {
  const s = initTower(big(60, 120, 10));
  towerReducer(s, { type: "pull", id: "r1" }); // warm-up
  const t0 = performance.now();
  const next = towerReducer(s, { type: "pull", id: "r0" });
  const dt = performance.now() - t0;
  expect(next.results.r0.state).toBe("fallen");
  expect(dt).toBeLessThan(50);
});
