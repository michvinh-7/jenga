"use client";

import { useCallback, useEffect, useState } from "react";
import type { Graph } from "@topple/core";
import { applyProgress, initialProgress, type Progress, type StreamEvent } from "./events";
import type { PaperSource } from "./source";
import type { TowerAction } from "./towerState";

export interface Live {
  source: PaperSource;
  paperId: string;
}

/** Fire-and-forget persistence of pull/restore/apply/undo; failures are surfaced, never swallowed. Inert without `live`. */
export function usePersist(live: Live | undefined) {
  const [saveError, setSaveError] = useState<string | null>(null);
  const source = live?.source;
  const paperId = live?.paperId;
  const persist = useCallback(
    (a: TowerAction, before: Graph) => {
      if (!source || !paperId) return;
      if (a.type !== "pull" && a.type !== "restore" && a.type !== "apply" && a.type !== "undo") return;
      if (a.type === "undo" && (before.overrides ?? []).length === 0) return;
      source.persist(paperId, a, before).then(
        () => setSaveError(null),
        (e) => setSaveError(`Couldn't save change: ${e instanceof Error ? e.message : String(e)}`),
      );
    },
    [source, paperId],
  );
  return { persist, saveError };
}

/** Subscribe to the paper's event stream, forwarding events to `dispatch` and tracking stage progress. */
export function useLiveStream(live: Live | undefined, dispatch: (a: TowerAction) => void): Progress {
  const [progress, setProgress] = useState<Progress>(initialProgress);
  const source = live?.source;
  const paperId = live?.paperId;
  useEffect(() => {
    if (!source || !paperId) return;
    return source.subscribe(paperId, (event: StreamEvent) => {
      setProgress((p) => applyProgress(p, event));
      dispatch({ type: "event", event });
    });
  }, [source, paperId, dispatch]);
  return progress;
}
