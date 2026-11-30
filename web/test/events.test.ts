import { computeStability, type Edge } from "@topple/core";
import { expect, test } from "vitest";
import {
  applyEvent,
  applyEventChecked,
  applyProgress,
  initialProgress,
  parsePipelineEvent,
  type StreamEvent,
} from "../lib/events";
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

const run = (events: StreamEvent[]) => events.reduce(applyProgress, initialProgress());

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

test("warnings are counted and never fail a stage or set the error", () => {
  expect(initialProgress().warnings).toBe(0);
  const p = run([
    { type: "stage", stage: "extract", status: "start" },
    { type: "warning", message: "Received a malformed event from the pipeline" },
    { type: "warning", message: "Received an unreadable update from the server" },
    { type: "stage", stage: "extract", status: "done" },
  ]);
  expect(p.warnings).toBe(2);
  expect(p.error).toBeNull();
  expect(p.stages.extract).toBe("done");
  expect(Object.values(p.stages)).not.toContain("failed");
});

test("a server error after warnings is still shown", () => {
  const p = run([
    { type: "stage", stage: "resolve", status: "start" },
    { type: "warning", message: "Received a malformed event from the pipeline" },
    { type: "error", stage: "resolve", message: "Crossref timed out" },
  ]);
  expect(p.error).toBe("Crossref timed out");
  expect(p.stages.resolve).toBe("failed");
  expect(p.warnings).toBe(1);
});

test("applyEventChecked flags graph events dropped by validation", () => {
  expect(applyEventChecked(emptyGraph(), { type: "edge", edge: refToClaim }).dropped).toBe(true);
  expect(applyEventChecked(emptyGraph(), { type: "node", node: { id: "x", layer: "citation" } }).dropped).toBe(true); // no status
  expect(applyEventChecked(emptyGraph(), { type: "node", node: demo.nodes[0] }).dropped).toBe(false);
  expect(applyEventChecked(emptyGraph(), { type: "stage", stage: "parse", status: "start" }).dropped).toBe(false);
  expect(applyEventChecked(emptyGraph(), { type: "warning", message: "x" }).dropped).toBe(false);
});

test("the reducer counts dropped stream events", () => {
  let s = initTower(emptyGraph());
  expect(s.dropped).toBe(0);
  s = towerReducer(s, { type: "event", event: { type: "edge", edge: refToClaim } });
  s = towerReducer(s, { type: "event", event: { type: "stage", stage: "parse", status: "start" } });
  s = towerReducer(s, { type: "event", event: { type: "node", node: demo.nodes[0] } });
  expect(s.dropped).toBe(1);
  expect(s.error).toBeNull();
  expect(s.graph.nodes).toHaveLength(1);
});
