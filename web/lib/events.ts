import { validateGraph, type Edge, type Graph, type GraphNode } from "@topple/core";

export type Stage = "parse" | "extract" | "resolve" | "check" | "grade" | "score";
export const STAGES: Stage[] = ["parse", "extract", "resolve", "check", "grade", "score"];

export type PipelineEvent =
  | { type: "stage"; stage: Stage; status: "start" | "done" }
  | { type: "node"; node: GraphNode }
  | { type: "edge"; edge: Edge }
  | { type: "graph"; graph: Graph }
  | { type: "error"; stage?: Stage; message: string };

/**
 * What a source delivers: server events plus a client-only `warning` for an update that couldn't be read
 * (unreadable or malformed). Warnings are counted, never fail a stage, and are not part of the wire contract.
 */
export type StreamEvent = PipelineEvent | { type: "warning"; message: string };

export type StageStatus = "pending" | "running" | "done" | "failed";
export interface Progress {
  stages: Record<Stage, StageStatus>;
  /** First server `error` or terminal client error (lost connection, invalid final graph). */
  error: string | null;
  /** Updates that couldn't be read (client-side warnings). */
  warnings: number;
}

export function emptyGraph(id = "pending"): Graph {
  return { paper: { id }, integrity: { status: "clean" }, nodes: [], edges: [], overrides: [], pulled: [] };
}

/** Pure. A candidate that fails validateGraph (e.g. an edge before its node) is dropped: `g` is returned. */
export function applyEvent(g: Graph, e: StreamEvent): Graph {
  return applyEventChecked(g, e).graph;
}

/** Like applyEvent, and says whether a node, edge or graph event was dropped because its result was invalid. */
export function applyEventChecked(g: Graph, e: StreamEvent): { graph: Graph; dropped: boolean } {
  let next: Graph;
  switch (e.type) {
    case "node": {
      const i = g.nodes.findIndex((n) => n.id === e.node.id);
      const nodes = i < 0 ? [...g.nodes, e.node] : g.nodes.map((n, j) => (j === i ? e.node : n));
      next = { ...g, nodes };
      break;
    }
    case "edge": {
      const same = (x: Edge) => x.from === e.edge.from && x.to === e.edge.to;
      const i = g.edges.findIndex(same);
      const edges = i < 0 ? [...g.edges, e.edge] : g.edges.map((x, j) => (j === i ? e.edge : x));
      next = { ...g, edges };
      break;
    }
    case "graph":
      next = e.graph;
      break;
    default:
      return { graph: g, dropped: false };
  }
  try {
    validateGraph(next);
  } catch {
    return { graph: g, dropped: true };
  }
  return { graph: next, dropped: false };
}

const isObj = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);
const isStage = (v: unknown): v is Stage => typeof v === "string" && (STAGES as string[]).includes(v);

/** Check the per-type payload of a decoded JSON value; null if malformed. Does not validate the graph itself. */
export function parsePipelineEvent(raw: unknown): PipelineEvent | null {
  if (!isObj(raw)) return null;
  switch (raw.type) {
    case "stage":
      return isStage(raw.stage) && (raw.status === "start" || raw.status === "done") ? (raw as PipelineEvent) : null;
    case "node":
      return isObj(raw.node) && typeof raw.node.id === "string" ? (raw as PipelineEvent) : null;
    case "edge":
      return isObj(raw.edge) && typeof raw.edge.from === "string" && typeof raw.edge.to === "string" ? (raw as PipelineEvent) : null;
    case "graph":
      return isObj(raw.graph) ? (raw as PipelineEvent) : null;
    case "error":
      return typeof raw.message === "string" && (raw.stage === undefined || isStage(raw.stage)) ? (raw as PipelineEvent) : null;
    default:
      return null;
  }
}

export function initialProgress(): Progress {
  return {
    stages: { parse: "pending", extract: "pending", resolve: "pending", check: "pending", grade: "pending", score: "pending" },
    error: null,
    warnings: 0,
  };
}

export function applyProgress(p: Progress, e: StreamEvent): Progress {
  const stages = { ...p.stages };
  switch (e.type) {
    case "stage":
      if (stages[e.stage] !== "failed") stages[e.stage] = e.status === "start" ? "running" : "done";
      return { ...p, stages };
    case "error": {
      if (p.error !== null) return p; // the first error is the cause; later ones must not replace it
      const failed = e.stage ?? STAGES.find((s) => stages[s] === "running") ?? STAGES.find((s) => stages[s] !== "done");
      if (failed) stages[failed] = "failed";
      return { ...p, stages, error: e.message };
    }
    case "warning":
      return { ...p, warnings: p.warnings + 1 };
    case "graph":
      for (const s of STAGES) if (stages[s] !== "failed") stages[s] = "done";
      return { ...p, stages };
    default:
      return p;
  }
}
