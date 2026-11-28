import { CONTEXT_DENT, GRADE, HEALTH, STABLE_MIN, WOBBLE_MIN } from "./constants";
import { applyOverrides } from "./overrides";
import type { BlockResult, Edge, Graph, GraphNode, State } from "./types";

/** Python's round(x, 9): toFixed rounds the exact binary value, as Python does. */
const round9 = (x: number): number => Number(x.toFixed(9));

export function stateFor(score: number): State {
  const s = round9(score);
  if (s >= STABLE_MIN) return "stable";
  if (s >= WOBBLE_MIN) return "wobbling";
  return "fallen";
}

const scored = (score: number): BlockResult => ({ score, state: stateFor(score) });
const none = (state: State): BlockResult => ({ score: null, state });

export function computeStability(input: Graph): Record<string, BlockResult> {
  const { graph: g, pins } = applyOverrides(input);
  const pulled = new Set(g.pulled ?? []);
  const byId = new Map<string, GraphNode>(g.nodes.map((n) => [n.id, n]));
  const inEdges = new Map<string, Edge[]>(g.nodes.map((n) => [n.id, []]));
  for (const e of g.edges) inEdges.get(e.to)!.push(e);
  const pinned = (id: string): number | undefined => (Object.hasOwn(pins, id) ? pins[id] : undefined);

  // Null prototype: node ids such as "__proto__" must be ordinary keys, as in Python dicts.
  const res: Record<string, BlockResult> = Object.create(null);

  // Layer 1: citations.
  for (const n of g.nodes) {
    if (n.layer !== "citation") continue;
    const pin = pinned(n.id);
    if (n.excluded) res[n.id] = none("excluded");
    else if (pulled.has(n.id)) res[n.id] = scored(0);
    else if (pin !== undefined) res[n.id] = scored(pin);
    else {
      const health = n.status ? HEALTH[n.status] : null;
      res[n.id] = health === null || health === undefined ? none("unresolved") : scored(health);
    }
  }

  const compute = (n: GraphNode): BlockResult => {
    if (n.excluded) return none("excluded");
    if (n.layer === "claim" && n.kind === "not_claim") return none("excluded");
    if (pulled.has(n.id)) return scored(0);
    const pin = pinned(n.id);
    if (pin !== undefined) return scored(pin);
    if (n.layer === "claim" && n.kind === "own_data") return scored(1);
    const edges = inEdges.get(n.id)!;
    if (n.layer === "claim" && edges.length === 0) return none("floating");
    const central: number[] = [];
    const context: number[] = [];
    for (const e of edges) {
      const sSrc = res[e.from].score;
      if (sSrc === null) continue;
      let grade: number;
      if (byId.get(e.from)!.layer === "citation") {
        if (e.verdict === "cant_verify") {
          if (round9(sSrc) === 1.0) continue;
          grade = 1.0; // damaged source always counts
        } else {
          grade = GRADE[e.verdict!]!;
        }
      } else {
        grade = 1.0;
      }
      (e.role === "central" ? central : context).push(grade * sSrc);
    }
    const hadCentral = edges.some((e) => e.role === "central");
    const mean = (xs: number[]) => xs.reduce((a, b) => a + b, 0) / xs.length;
    if (hadCentral && central.length === 0) return none("unscored");
    if (!hadCentral) return context.length === 0 ? none("unscored") : scored(mean(context));
    const dent = context.length ? CONTEXT_DENT * (1 - mean(context)) : 0;
    return scored(Math.min(...central) * (1 - dent));
  };

  // Layers 2 and 3: claims, then conclusions.
  for (const layer of ["claim", "conclusion"] as const) {
    for (const n of g.nodes) if (n.layer === layer) res[n.id] = compute(n);
  }
  return res;
}

/** Pure: new graph with `id` added to `pulled` (no duplicates). */
export function pull(g: Graph, id: string): Graph {
  const pulled = g.pulled ?? [];
  return { ...g, pulled: pulled.includes(id) ? [...pulled] : [...pulled, id] };
}

/** Pure: new graph with `id` removed from `pulled`. */
export function restore(g: Graph, id: string): Graph {
  return { ...g, pulled: (g.pulled ?? []).filter((p) => p !== id) };
}

const TOL = 1e-9;

/**
 * Citation ids whose weakness sank `id` (sorted, unique). Mirrors Python `sinking_sources`:
 * follows the edges that set the score; when the central minimum is healthy (1.0) the
 * context sources that dented it are blamed instead. Pinned/own-data blocks stop the walk;
 * stable, unscored, floating, excluded, pinned blocks and citations return [].
 */
export function sinkingSources(input: Graph, results: Record<string, BlockResult>, id: string): string[] {
  const { graph: g, pins } = applyOverrides(input);
  const pulled = new Set(g.pulled ?? []);
  const byId = new Map<string, GraphNode>(g.nodes.map((n) => [n.id, n]));
  const inEdges = new Map<string, Edge[]>(g.nodes.map((n) => [n.id, []]));
  for (const e of g.edges) inEdges.get(e.to)!.push(e);

  const strength = (e: Edge): number | null => {
    const sSrc = results[e.from].score;
    if (sSrc === null) return null;
    if (byId.get(e.from)!.layer === "citation") {
      if (e.verdict === "cant_verify") return round9(sSrc) === 1.0 ? null : sSrc;
      return GRADE[e.verdict!]! * sSrc;
    }
    return sSrc;
  };

  const walk = (nid: string): Set<string> => {
    const n = byId.get(nid)!;
    const r = results[nid];
    const out = new Set<string>();
    if (r.state !== "wobbling" && r.state !== "fallen") return out;
    if (n.layer === "citation" || Object.hasOwn(pins, nid) || pulled.has(nid) || n.excluded) return out;
    if (n.layer === "claim" && n.kind === "own_data") return out;
    const central: [Edge, number][] = [];
    const context: [Edge, number][] = [];
    for (const e of inEdges.get(nid)!) {
      const s = strength(e);
      if (s !== null) (e.role === "central" ? central : context).push([e, s]);
    }
    let chosen: [Edge, number][] = [];
    if (central.length) {
      const low = Math.min(...central.map(([, s]) => s));
      chosen = central.filter(([, s]) => s - low <= TOL);
      if (low >= 1 - TOL) {
        // Rule: if the central minimum comes from a healthy source (strength 1.0), blame
        // only the context sources with strength < 1.0 (replace, do not add to, the central ones).
        const dented = context.filter(([, s]) => s < 1 - TOL);
        if (dented.length) chosen = dented;
      }
    } else if (context.length) {
      const low = Math.min(...context.map(([, s]) => s));
      chosen = context.filter(([, s]) => s - low <= TOL);
    }
    for (const [e] of chosen) {
      if (byId.get(e.from)!.layer === "citation") out.add(e.from);
      else for (const x of walk(e.from)) out.add(x);
    }
    return out;
  };

  if (!byId.has(id)) return [];
  return [...walk(id)].sort();
}
