import Ajv2020, { type AnySchema } from "ajv/dist/2020";
import schema from "../../contract/graph.schema.json" with { type: "json" };
import type { Graph } from "./types";

/** The graph violates the contract (mirrors Python schema.GraphError). */
export class GraphError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "GraphError";
  }
}

// Compiled once from the shared contract, the same file Python generates and tests against.
const checkSchema = new Ajv2020({ strict: false, allErrors: false }).compile<Graph>(schema as AnySchema);

/**
 * Throw GraphError unless `g` matches contract/graph.schema.json and the structural rules of
 * Python `validate_graph`. `make` lets applyOverrides report an invalid *result* as OverrideError.
 */
export function validateGraph(g: unknown, make: (m: string) => Error = (m) => new GraphError(m)): asserts g is Graph {
  if (!checkSchema(g)) {
    const e = checkSchema.errors?.[0];
    throw make(`invalid graph: ${e ? `${e.instancePath || "/"} ${e.message}` : "schema mismatch"}`);
  }
  const graph = g as Graph;
  const layers = new Map<string, string>();
  for (const n of graph.nodes) {
    if (layers.has(n.id)) throw make(`duplicate node id '${n.id}'`);
    layers.set(n.id, n.layer);
    const hasStatus = n.status !== undefined && n.status !== null;
    if (n.layer === "citation" && !hasStatus) throw make(`citation '${n.id}' requires a status`);
    if (n.layer !== "citation" && hasStatus) {
      throw make(`${n.layer} '${n.id}' must not have a status (only citations do)`);
    }
  }
  const seen = new Set<string>();
  for (const e of graph.edges) {
    const name = `${e.from}->${e.to}`;
    for (const end of [e.from, e.to]) {
      if (!layers.has(end)) throw make(`edge ${name} references missing node '${end}'`);
    }
    const a = layers.get(e.from)!;
    const b = layers.get(e.to)!;
    if (!((a === "citation" && b === "claim") || (a === "claim" && b === "conclusion"))) {
      throw make(`edge ${name} goes ${a}->${b}; only citation->claim and claim->conclusion are allowed`);
    }
    const key = JSON.stringify([e.from, e.to]);
    if (seen.has(key)) throw make(`duplicate edge ${name}`);
    seen.add(key);
    const hasVerdict = e.verdict !== undefined && e.verdict !== null;
    if (a === "citation" && !hasVerdict) throw make(`edge ${name} from a citation requires a verdict`);
    if (a !== "citation" && hasVerdict) throw make(`edge ${name} must not have a verdict (source is not a citation)`);
  }
}
