import { applyOverrides, computeStability, sinkingSources, type Graph } from "@topple/core";
import { displayName } from "./names";

const MAX_NAMED = 3;
const list = (names: string[]) =>
  names.length <= 1 ? (names[0] ?? "") : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;

/**
 * A short plain sentence about what a pull or override did to the claims and conclusions: which wobble or fall and
 * which source sank them. Built only from the engine's results and sinking sources, so nothing here is invented.
 * Null when nothing was pulled or overridden.
 */
export function whatHappened(graph: Graph): string | null {
  const pulled = graph.pulled ?? [];
  const touched = new Set([...pulled, ...(graph.overrides ?? []).flatMap((o) => [o.node, ...(o.edge ?? [])].filter((x): x is string => !!x))]);
  if (touched.size === 0) return null;
  try {
    const results = computeStability(graph);
    const applied = applyOverrides(graph).graph;
    const byId = new Map(applied.nodes.map((n) => [n.id, n]));
    const parts: string[] = [];
    for (const n of applied.nodes) {
      if (n.layer === "citation" || touched.has(n.id)) continue;
      const state = results[n.id]?.state;
      if (state !== "wobbling" && state !== "fallen") continue;
      const sinking = sinkingSources(graph, results, n.id);
      if (!sinking.some((s) => touched.has(s))) continue;
      const verb = state === "fallen" ? "falls" : "wobbles";
      const direct = applied.edges.filter((e) => e.to === n.id && e.role === "central");
      const alone = sinking.length === 1 && direct.length === 1 && direct[0].from === sinking[0];
      const name = displayName(n, n.id);
      const causes = list(sinking.map((s) => displayName(byId.get(s), s)));
      parts.push(alone ? `${name} rested on ${causes} alone, so it ${verb}.` : `${name} depended on ${causes}, so it ${verb}.`);
    }
    if (parts.length === 0) return "Nothing else is affected.";
    const shown = parts.slice(0, MAX_NAMED);
    const more = parts.length - shown.length;
    return more > 0 ? `${shown.join(" ")} And ${more} more.` : shown.join(" ");
  } catch {
    return null; // an invalid override is reported by the tower itself
  }
}
