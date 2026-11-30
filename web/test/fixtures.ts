import type { Graph } from "@topple/core";
import demoJson from "../public/papers/demo.json";

export const demo = demoJson as Graph;

/** Synthetic paper: `refs` citations feeding `claims` claims feeding `conclusions` conclusions. */
export function big(refs: number, claims: number, conclusions: number): Graph {
  const statuses = ["ok", "ok", "corrected", "concern", "ok", "retracted"] as const;
  const verdicts = ["supported", "partly", "supported", "cant_verify", "contradicted"] as const;
  const nodes: Graph["nodes"] = [];
  const edges: Graph["edges"] = [];
  for (let i = 0; i < refs; i++) nodes.push({ id: `r${i}`, layer: "citation", status: statuses[i % 6] });
  for (let i = 0; i < claims; i++) nodes.push({ id: `c${i}`, layer: "claim", kind: "cited" });
  for (let i = 0; i < conclusions; i++) nodes.push({ id: `k${i}`, layer: "conclusion" });
  for (let i = 0; i < claims; i++) {
    edges.push({ from: `r${i % refs}`, to: `c${i}`, role: "central", verdict: verdicts[i % 5] });
    edges.push({ from: `r${(i * 7 + 1) % refs}`, to: `c${i}`, role: i % 3 === 0 ? "central" : "context", verdict: verdicts[(i + 1) % 5] });
    edges.push({ from: `c${i}`, to: `k${i % conclusions}`, role: i % 4 === 0 ? "context" : "central" });
  }
  return { paper: { id: "big" }, integrity: { status: "clean" }, nodes, edges, overrides: [], pulled: [] };
}

import { emptyGraph as emptyGraphFor, STAGES, type PipelineEvent } from "../lib/events";

export const emptyGraph = () => emptyGraphFor("mock");

/** Stage events, then demo nodes then demo edges. Deliberately no final `graph` event. */
export const mockEvents: PipelineEvent[] = [
  ...STAGES.flatMap((stage): PipelineEvent[] => [
    { type: "stage", stage, status: "start" },
    { type: "stage", stage, status: "done" },
  ]),
  ...demo.nodes.map((node): PipelineEvent => ({ type: "node", node })),
  ...demo.edges.map((edge): PipelineEvent => ({ type: "edge", edge })),
];
