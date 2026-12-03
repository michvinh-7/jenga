import type { BlockResult, Graph, GraphNode } from "@topple/core";

/** The source was found, but nobody could ask whether it has been retracted: it scores as healthy, unproven. */
export const retractionUnchecked = (n: GraphNode) =>
  n.layer === "citation" && n.status === "ok" && n.evidence?.notice_check === "unavailable";

export interface Tally {
  sources: number;
  retracted: number;
  notFound: number;
  /** Sources whose lookup never resolved: nothing is known about them either way. */
  unresolved: number;
  /** Edges from a citation whose verdict is cant_verify. */
  cantVerify: number;
  /** Sources found whose retraction check never ran. */
  unchecked: number;
  conclusionsAtRisk: number;
  conclusions: number;
}

/** Counts for the tally caption and panel. Pass the graph after applyOverrides, plus the scores for it. */
export function tally(graph: Graph, results: Record<string, BlockResult>): Tally {
  const citations = new Set<string>();
  const t: Tally = { sources: 0, retracted: 0, notFound: 0, unresolved: 0, cantVerify: 0, unchecked: 0, conclusionsAtRisk: 0, conclusions: 0 };
  for (const n of graph.nodes) {
    if (n.layer === "citation") {
      citations.add(n.id);
      t.sources++;
      if (n.status === "retracted") t.retracted++;
      if (n.status === "not_found") t.notFound++;
      if (n.status === "unresolved") t.unresolved++;
      if (retractionUnchecked(n)) t.unchecked++;
    } else if (n.layer === "conclusion") {
      t.conclusions++;
      const state = results[n.id]?.state;
      if (state === "wobbling" || state === "fallen") t.conclusionsAtRisk++;
    }
  }
  for (const e of graph.edges) {
    if (e.verdict === "cant_verify" && citations.has(e.from)) t.cantVerify++;
  }
  return t;
}

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** The tally caption, e.g. "4 sources, 1 retracted, 1 not found, 2 links can't verify". Zero counts are omitted except sources. */
export function tallyCaption(t: Tally): string {
  const parts = [plural(t.sources, "source", "sources")];
  if (t.retracted) parts.push(`${t.retracted} retracted`);
  if (t.notFound) parts.push(`${t.notFound} not found`);
  if (t.unresolved) parts.push(`${t.unresolved} couldn't be looked up`);
  if (t.unchecked) parts.push(`${t.unchecked} not checked for retraction`);
  if (t.cantVerify) parts.push(`${plural(t.cantVerify, "link", "links")} can't verify`);
  return parts.join(", ");
}
