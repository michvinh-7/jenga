import { computeStability, type Edge } from "@jenga/core";
import { expect, test } from "vitest";
import { applyEvent, applyProgress, initialProgress, parsePipelineEvent, type PipelineEvent } from "../lib/events";
import { towerReducer, initTower } from "../lib/towerState";
import { demo, emptyGraph, mockEvents } from "./fixtures";

const refToClaim: Edge = { from: "ref2", to: "claimB", role: "central", verdict: "supported" };

test("events build the graph incrementally", () => {
  let g = emptyGraph();
  for (const e of mockEvents) g = applyEvent(g, e);
  expect(computeStability(g).con2.state).toBe("fallen");
  expect(g.nodes).toHaveLength(demo.nodes.length);
  expect(g.edges).toHaveLength(demo.edges.length);
});

test("edge before its node waits", () => {
  const g = applyEvent(emptyGraph(), { type: "edge", edge: refToClaim });
  expect(g.edges).toHaveLength(0);
});

test("node and edge events replace by id and pair; stage and error leave the graph", () => {
  let g = emptyGraph();
  for (const e of mockEvents) g = applyEvent(g, e);
  const renamed = applyEvent(g, { type: "node", node: { ...demo.nodes[0], label: "Renamed" } });
  expect(renamed.nodes).toHaveLength(g.nodes.length);
  expect(renamed.nodes[0].label).toBe("Renamed");
  const reverdict = applyEvent(g, { type: "edge", edge: { ...refToClaim, verdict: "contradicted" } });
  expect(reverdict.edges).toHaveLength(g.edges.length);
  expect(applyEvent(g, { type: "stage", stage: "parse", status: "start" })).toBe(g);
  expect(applyEvent(g, { type: "error", message: "x" })).toBe(g);
});

test("graph event replaces everything", () => {
  const g = applyEvent(emptyGraph(), { type: "graph", graph: demo });
  expect(g).toBe(demo);
});

test("reducer applies events and rescoring", () => {
  let s = initTower(emptyGraph());
  for (const e of mockEvents) s = towerReducer(s, { type: "event", event: e });
  expect(s.results.con2.state).toBe("fallen");
  expect(s.error).toBeNull();
});

const run = (events: PipelineEvent[]) => events.reduce(applyProgress, initialProgress());

test("stage start and done move the strip", () => {
  const p = run([
    { type: "stage", stage: "parse", status: "start" },
    { type: "stage", stage: "parse", status: "done" },
    { type: "stage", stage: "extract", status: "start" },
  ]);
  expect(p.stages).toMatchObject({ parse: "done", extract: "running", resolve: "pending" });
});

test("error with a stage fails that stage and keeps the message", () => {
  const p = run([{ type: "stage", stage: "parse", status: "done" }, { type: "error", stage: "resolve", message: "Crossref timed out" }]);
  expect(p.stages.resolve).toBe("failed");
  expect(p.stages.parse).toBe("done");
  expect(p.error).toBe("Crossref timed out");
});

test("error without a stage fails the running stage, else the first not-done one", () => {
  const running = run([{ type: "stage", stage: "parse", status: "done" }, { type: "stage", stage: "extract", status: "start" }, { type: "error", message: "boom" }]);
  expect(running.stages.extract).toBe("failed");
  const idle = run([{ type: "stage", stage: "parse", status: "done" }, { type: "error", message: "lost" }]);
  expect(idle.stages.extract).toBe("failed");
});

test("a later error does not replace the first", () => {
  const p = run([{ type: "error", stage: "resolve", message: "Crossref timed out" }, { type: "error", message: "Connection lost" }]);
  expect(p.error).toBe("Crossref timed out");
  expect(Object.values(p.stages).filter((s) => s === "failed")).toHaveLength(1);
});

test("parsePipelineEvent accepts well-formed events and rejects malformed ones", () => {
  expect(parsePipelineEvent({ type: "node", node: demo.nodes[0] })).toEqual({ type: "node", node: demo.nodes[0] });
  expect(parsePipelineEvent({ type: "error", stage: "check", message: "x" })).not.toBeNull();
  const bad = [null, "x", {}, { type: "node" }, { type: "node", node: {} }, { type: "edge", edge: { from: "a" } }, { type: "graph" }, { type: "stage", stage: "nope", status: "start" }, { type: "stage", stage: "parse", status: "x" }, { type: "error" }, { type: "error", stage: "nope", message: "m" }, { type: "zzz" }];
  for (const b of bad) expect(parsePipelineEvent(b)).toBeNull();
});

test("graph event marks every not-failed stage done", () => {
  const p = run([{ type: "error", stage: "check", message: "bad" }, { type: "graph", graph: demo }]);
  expect(p.stages.check).toBe("failed");
  expect(p.stages).toMatchObject({ parse: "done", score: "done" });
});
