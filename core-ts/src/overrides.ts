import type { Edge, Graph, GraphNode, Override } from "./types";

const KINDS = ["cited", "own_data", "not_claim"];

export class OverrideError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "OverrideError";
  }
}

/** Port of schema.validate_graph; throws OverrideError (the only caller is applyOverrides). */
function validateGraph(g: Graph): void {
  const bad = (m: string) => new OverrideError(`overrides produce an invalid graph: ${m}`);
  const layers = new Map<string, string>();
  for (const n of g.nodes) {
    if (layers.has(n.id)) throw bad(`duplicate node id '${n.id}'`);
    layers.set(n.id, n.layer);
  }
  const seen = new Set<string>();
  for (const e of g.edges) {
    const name = `${e.from}->${e.to}`;
    for (const end of [e.from, e.to]) {
      if (!layers.has(end)) throw bad(`edge ${name} references missing node '${end}'`);
    }
    const a = layers.get(e.from)!;
    const b = layers.get(e.to)!;
    if (!((a === "citation" && b === "claim") || (a === "claim" && b === "conclusion"))) {
      throw bad(`edge ${name} goes ${a}->${b}; only citation->claim and claim->conclusion are allowed`);
    }
    const key = JSON.stringify([e.from, e.to]);
    if (seen.has(key)) throw bad(`duplicate edge ${name}`);
    seen.add(key);
    const hasVerdict = e.verdict !== undefined && e.verdict !== null;
    if (a === "citation" && !hasVerdict) throw bad(`edge ${name} from a citation requires a verdict`);
    if (a !== "citation" && hasVerdict) throw bad(`edge ${name} must not have a verdict (source is not a citation)`);
  }
}

/**
 * Replay the ordered override list. Returns a new graph with structural ops applied and the
 * pins {node_id: score}. The input is never mutated; `overrides` is kept on the result.
 */
export function applyOverrides(g: Graph): { graph: Graph; pins: Record<string, number> } {
  const out: Graph = structuredClone(g);
  out.overrides = out.overrides ?? [];
  out.pulled = out.pulled ?? [];
  for (const n of out.nodes) {
    if (n.layer === "claim" && (n.kind === undefined || n.kind === null)) n.kind = "cited";
  }
  const nodes = new Map<string, GraphNode>(out.nodes.map((n) => [n.id, n]));
  const pins: Record<string, number> = {};

  const fail = (i: number, o: Override, msg: string) =>
    new OverrideError(`override ${i} (${JSON.stringify(o)}): ${msg}`);

  const findEdge = (i: number, o: Override): Edge => {
    if (!o.edge) throw fail(i, o, "requires edge");
    const e = out.edges.find((x) => x.from === o.edge![0] && x.to === o.edge![1]);
    if (!e) throw fail(i, o, `edge ${o.edge[0]}->${o.edge[1]} does not exist`);
    return e;
  };
  const findNode = (i: number, o: Override): GraphNode => {
    if (o.node === undefined || o.node === null) throw fail(i, o, "requires node");
    const n = nodes.get(o.node);
    if (!n) throw fail(i, o, `node '${o.node}' does not exist`);
    return n;
  };

  (g.overrides ?? []).forEach((o, i) => {
    switch (o.op) {
      case "set_verdict": {
        const e = findEdge(i, o);
        if (!o.verdict) throw fail(i, o, "requires verdict");
        e.verdict = o.verdict;
        break;
      }
      case "set_role": {
        const e = findEdge(i, o);
        if (!o.role) throw fail(i, o, "requires role");
        e.role = o.role;
        break;
      }
      case "delete_edge": {
        out.edges.splice(out.edges.indexOf(findEdge(i, o)), 1);
        break;
      }
      case "add_edge": {
        if (!o.edge || !o.role) throw fail(i, o, "requires edge and role");
        const [src, dst] = o.edge;
        const s = nodes.get(src);
        if (!s || !nodes.has(dst)) throw fail(i, o, `edge ${src}->${dst} references a missing node`);
        const fromCitation = s.layer === "citation";
        if (fromCitation && !o.verdict) throw fail(i, o, "an edge from a citation requires a verdict");
        out.edges = out.edges.filter((e) => !(e.from === src && e.to === dst));
        out.edges.push({ from: src, to: dst, role: o.role, verdict: fromCitation ? o.verdict! : null });
        break;
      }
      case "reclassify": {
        const n = findNode(i, o);
        if (n.layer !== "claim") throw fail(i, o, `reclassify applies only to claims, '${n.id}' is a ${n.layer}`);
        if (typeof o.value !== "string" || !KINDS.includes(o.value)) {
          throw fail(i, o, `value must be one of ${KINDS.join(", ")}`);
        }
        n.kind = o.value as GraphNode["kind"];
        break;
      }
      case "exclude":
        findNode(i, o).excluded = true;
        break;
      case "pin": {
        findNode(i, o);
        const v = o.value;
        if (typeof v !== "number" || !(v >= 0 && v <= 1)) throw fail(i, o, "value must be a number in [0, 1]");
        if (!o.reason || !o.reason.trim()) throw fail(i, o, "requires a non-empty reason");
        pins[o.node!] = v;
        break;
      }
    }
  });

  validateGraph(out);
  return { graph: out, pins };
}
