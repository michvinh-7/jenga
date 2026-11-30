import { useCallback, useLayoutEffect, useReducer, useRef } from "react";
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
} from "@topple/core";
import { applyEventChecked, type StreamEvent } from "./events";

// No "use client" here: the file has no JSX or server-only code, so a client component can import
// useTower while server code and plain vitest tests import the pure functions. All scoring and override
// rules live in @topple/core; this module only holds state around them.

export type TowerAction =
  | { type: "pull"; id: string }
  | { type: "restore"; id: string }
  | { type: "apply"; ops: Override[] }
  | { type: "undo" }
  | { type: "load"; graph: Graph }
  | { type: "event"; event: StreamEvent };

export interface TowerState {
  graph: Graph;
  results: Record<string, BlockResult>;
  error: string | null;
  /** Stream events dropped because the graph they produced failed validation (shown as warnings). */
  dropped: number;
}

/** Validate and score `graph`. Throws GraphError (or OverrideError) if it cannot be scored. */
export function initTower(graph: Graph): TowerState {
  validateGraph(graph);
  return { graph, results: computeStability(graph), error: null, dropped: 0 };
}

/** The override list after an undo: everything but the last override. */
export function withoutLastOverride(g: Graph): Override[] {
  return (g.overrides ?? []).slice(0, -1);
}

/** The graph after `a`, or null when a stream event was dropped because its result failed validation. */
function nextGraph(s: TowerState, a: TowerAction): Graph | null {
  switch (a.type) {
    case "pull":
      return pull(s.graph, a.id);
    case "restore":
      return restore(s.graph, a.id);
    case "apply":
      return { ...s.graph, overrides: [...(s.graph.overrides ?? []), ...a.ops] };
    case "undo":
      return (s.graph.overrides ?? []).length === 0 ? s.graph : { ...s.graph, overrides: withoutLastOverride(s.graph) };
    case "load":
      return a.graph;
    case "event": {
      const { graph, dropped } = applyEventChecked(s.graph, a.event);
      return dropped ? null : graph;
    }
  }
}

export function towerReducer(s: TowerState, a: TowerAction): TowerState {
  try {
    const graph = nextGraph(s, a);
    if (graph === null) return { ...s, dropped: s.dropped + 1 };
    validateGraph(graph);
    return { ...s, graph, results: computeStability(graph), error: null };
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

/** `onAction` also gets the graph the action was dispatched against (an undo persists the list after it). */
export function useTower(
  initial: Graph,
  onAction?: (a: TowerAction, before: Graph) => void,
): TowerState & { dispatch(a: TowerAction): void; sinking(id: string): string[] } {
  const [state, rawDispatch] = useReducer(towerReducer, initial, initTower);
  const latest = useRef(state.graph);
  // Synced after each commit, before the browser can deliver the next user event.
  useLayoutEffect(() => {
    latest.current = state.graph;
  });
  const dispatch = useCallback(
    (a: TowerAction) => {
      rawDispatch(a);
      onAction?.(a, latest.current);
    },
    [onAction],
  );
  const sinking = (id: string) => sinkingSources(state.graph, state.results, id);
  return { ...state, dispatch, sinking };
}
