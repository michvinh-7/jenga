import { CONTEXT_DENT, GRADE, HEALTH, STABLE_MIN, WOBBLE_MIN } from "./constants";
import { applyOverrides } from "./overrides";
import type { BlockResult, Edge, Graph, GraphNode, State } from "./types";

/**
 * Stand-in for Python's round(x, 9). Both round the exact binary value, but they break exact
 * ties differently: toFixed rounds half-up, Python half-to-even. That cannot flip a threshold:
 * the only tie that could matter sits just below a threshold (0.75, 0.40, or 1.0 for the
 * can't-verify check), and those values' 9-digit forms (750000000, 400000000, 1000000000) are
 * even, so half-to-even rounds such a tie up as well. (No double is an exact tie anyway: the
 * halfway points have a factor of 5 in their denominator.)
 */
const round9 = (x: number): number => Number(x.toFixed(9));

export function stateFor(score: number): State {
  const s = round9(score);
  if (s >= STABLE_MIN) return "stable";
  if (s >= WOBBLE_MIN) return "wobbling";
  return "fallen";
}

/** Smallest value of a non-empty list (a loop: `Math.min(...xs)` overflows the stack on huge fan-in). */
const minOf = (xs: number[]): number => {
  let m = Infinity;
  for (const x of xs) if (x < m) m = x;
  return m;
};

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
    return scored(minOf(central) * (1 - dent));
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

/** Ascending by Unicode code point, like Python's `sorted` on str (JS `sort()` uses UTF-16 units). */
const byCodePoint = (a: string, b: string): number => {
  const A = Array.from(a, (c) => c.codePointAt(0)!);
  const B = Array.from(b, (c) => c.codePointAt(0)!);
  for (let i = 0; i < Math.min(A.length, B.length); i++) if (A[i] !== B[i]) return A[i] - B[i];
  return A.length - B.length;
};

/**
 * Ids of the blocks that sank `id` (sorted, unique). Mirrors Python `sinking_sources`.
 * Gate (requested block only): it must be wobbling or fallen and not a citation; otherwise [].
 * Walk: a pulled or pinned block is itself the cause (so the list may hold claim or conclusion
 * ids); otherwise take the central edges at the central minimum, or, when that minimum is 1.0,
 * the context edges with strength < 1.0; with no central edges, the context edges at their
 * minimum. Citation sources are emitted; non-citation sources scoring < 1.0 are walked;
 * own-data and excluded blocks contribute nothing.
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

  const walk = (nid: string, out: Set<string>): void => {
    const n = byId.get(nid)!;
    if (n.excluded) return;
    if (pulled.has(nid) || Object.hasOwn(pins, nid)) {
      out.add(nid); // the override itself is the cause
      return;
    }
    if (n.layer === "claim" && n.kind === "own_data") return;
    const central: [Edge, number][] = [];
    const context: [Edge, number][] = [];
    for (const e of inEdges.get(nid)!) {
      const s = strength(e);
      if (s !== null) (e.role === "central" ? central : context).push([e, s]);
    }
    let chosen: [Edge, number][] = [];
    if (central.length) {
      const low = minOf(central.map(([, s]) => s));
      // Healthy central minimum (1.0): only the context dent sank it.
      chosen = low >= 1 - TOL ? context.filter(([, s]) => s < 1 - TOL) : central.filter(([, s]) => s - low <= TOL);
    } else if (context.length) {
      const low = minOf(context.map(([, s]) => s));
      chosen = context.filter(([, s]) => s - low <= TOL);
    }
    for (const [e, s] of chosen) {
      if (byId.get(e.from)!.layer === "citation") out.add(e.from);
      else if (s < 1 - TOL) walk(e.from, out);
    }
  };

  const n = byId.get(id);
  if (!n || n.layer === "citation") return [];
  const state = results[id].state;
  if (state !== "wobbling" && state !== "fallen") return [];
  const out = new Set<string>();
  walk(id, out);
  return [...out].sort(byCodePoint);
}
