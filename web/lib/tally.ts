import type { BlockResult, Graph } from "@topple/core";

export interface Tally {
  sources: number;
  retracted: number;
  notFound: number;
  /** Edges from a citation whose verdict is cant_verify. */
  cantVerify: number;
  conclusionsAtRisk: number;
  conclusions: number;
}

/** Counts for the tally caption and panel. Pass the graph after applyOverrides, plus the scores for it. */
export function tally(graph: Graph, results: Record<string, BlockResult>): Tally {
  const citations = new Set<string>();
  const t: Tally = { sources: 0, retracted: 0, notFound: 0, cantVerify: 0, conclusionsAtRisk: 0, conclusions: 0 };
  for (const n of graph.nodes) {
    if (n.layer === "citation") {
      citations.add(n.id);
      t.sources++;
      if (n.status === "retracted") t.retracted++;
      if (n.status === "not_found") t.notFound++;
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

/** The mono caption, e.g. "4 sources · 1 retracted · 1 not found · 2 links can't verify". Zero counts are omitted except sources. */
export function tallyCaption(t: Tally): string {
  const parts = [plural(t.sources, "source", "sources")];
  if (t.retracted) parts.push(`${t.retracted} retracted`);
  if (t.notFound) parts.push(`${t.notFound} not found`);
  if (t.cantVerify) parts.push(`${plural(t.cantVerify, "link", "links")} can't verify`);
  return parts.join(" · ");
}
