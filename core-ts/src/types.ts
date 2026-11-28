// Hand-written to match contract/graph.schema.json; the parity test validates fixtures against the schema.
export type Layer = "citation" | "claim" | "conclusion";
export type CitationStatus = "ok" | "corrected" | "concern" | "retracted" | "not_found" | "unresolved";
export type ClaimKind = "cited" | "own_data" | "not_claim";
export type Verdict = "supported" | "partly" | "contradicted" | "cant_verify";
export type Role = "central" | "context";
export type Op = "set_verdict" | "set_role" | "delete_edge" | "add_edge" | "reclassify" | "exclude" | "pin";
export type State = "stable" | "wobbling" | "fallen" | "unscored" | "floating" | "unresolved" | "excluded";

export interface GraphNode {
  id: string;
  layer: Layer;
  label?: string | null;
  text?: string | null;
  page?: number | null;
  doi?: string | null;
  status?: CitationStatus | null;
  kind?: ClaimKind | null;
  evidence?: Record<string, unknown> | null;
  excluded?: boolean;
  /** Output only; ignored by the engine. */
  health?: number | null;
}

export interface Edge {
  from: string;
  to: string;
  role: Role;
  verdict?: Verdict | null;
  evidence?: Record<string, unknown> | null;
}

export interface Override {
  op: Op;
  by: "user" | "claude";
  node?: string | null;
  edge?: [string, string] | null;
  value?: string | number | null;
  role?: Role | null;
  verdict?: Verdict | null;
  reason?: string | null;
}

export interface Graph {
  paper: Record<string, unknown>;
  integrity: Record<string, unknown>;
  nodes: GraphNode[];
  edges: Edge[];
  overrides?: Override[];
  pulled?: string[];
  model?: string | null;
  /** Output only; ignored by the engine. */
  stability?: Record<string, number | null> | null;
}

export interface BlockResult {
  score: number | null;
  state: State;
}
