import { useCallback, useReducer } from "react";
import {
  computeStability,
  GraphError,
  OverrideError,
  pull,
  restore,
  sinkingSources,
  validateGraph,
  type BlockResult,
  type Graph,
  type Override,
} from "@jenga/core";
import { applyEvent, type PipelineEvent } from "./events";

// No "use client" here: the file has no JSX or server-only code, so a client component can import
// useTower while server code and plain vitest tests import the pure functions. All scoring and override
// rules live in @jenga/core; this module only holds state around them.

export type TowerAction =
  | { type: "pull"; id: string }
  | { type: "restore"; id: string }
  | { type: "apply"; ops: Override[] }
  | { type: "load"; graph: Graph }
  | { type: "event"; event: PipelineEvent };

export interface TowerState {
  graph: Graph;
  results: Record<string, BlockResult>;
  error: string | null;
}

/** Validate and score `graph`. Throws GraphError (or OverrideError) if it cannot be scored. */
export function initTower(graph: Graph): TowerState {
  validateGraph(graph);
  return { graph, results: computeStability(graph), error: null };
}

function nextGraph(s: TowerState, a: TowerAction): Graph {
  switch (a.type) {
    case "pull":
      return pull(s.graph, a.id);
    case "restore":
      return restore(s.graph, a.id);
    case "apply":
      return { ...s.graph, overrides: [...(s.graph.overrides ?? []), ...a.ops] };
    case "load":
      return a.graph;
    case "event":
      return applyEvent(s.graph, a.event);
  }
}

export function towerReducer(s: TowerState, a: TowerAction): TowerState {
  try {
    const graph = nextGraph(s, a);
    validateGraph(graph);
    return { graph, results: computeStability(graph), error: null };
  } catch (e) {
    if (e instanceof OverrideError || e instanceof GraphError) return { ...s, error: e.message };
    throw e;
  }
}

/** Score `s.graph` with `ops` appended without changing state. Throws OverrideError/GraphError like core. */
export function previewOps(
  s: TowerState,
  ops: Override[],
): { results: Record<string, BlockResult>; changed: string[] } {
  const results = computeStability({ ...s.graph, overrides: [...(s.graph.overrides ?? []), ...ops] });
  const changed = Object.keys(results).filter((id) => {
    const before = s.results[id];
    return !before || before.score !== results[id].score || before.state !== results[id].state;
  });
  return { results, changed: changed.sort() };
}

export function useTower(
  initial: Graph,
  onAction?: (a: TowerAction) => void,
): TowerState & { dispatch(a: TowerAction): void; sinking(id: string): string[] } {
  const [state, rawDispatch] = useReducer(towerReducer, initial, initTower);
  const dispatch = useCallback(
    (a: TowerAction) => {
      rawDispatch(a);
      onAction?.(a);
    },
    [onAction],
  );
  const sinking = (id: string) => sinkingSources(state.graph, state.results, id);
  return { ...state, dispatch, sinking };
}
