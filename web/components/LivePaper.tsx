"use client";

import { useCallback, useMemo } from "react";
import { emptyGraph } from "../lib/events";
import { createApiSource } from "../lib/source";
import { paperTitle, summarize, updatePaper } from "../lib/history";
import PaperView from "./PaperView";

export default function LivePaper({ apiUrl, id }: { apiUrl: string; id: string }) {
  const graph = useMemo(() => emptyGraph(id), [id]);
  const live = useMemo(() => ({ source: createApiSource(apiUrl), paperId: id }), [apiUrl, id]);
  // Keep this device's history entry current: the title once the paper is read, a summary once it is scored.
  const onSnapshot = useCallback(
    ({ graph: g, results, done, failed }: Parameters<NonNullable<React.ComponentProps<typeof PaperView>["onSnapshot"]>>[0]) => {
      if (g.nodes.length === 0 && !failed) return;
      const title = paperTitle(g);
      updatePaper(id, {
        ...(title ? { title } : {}),
        ...(g.nodes.length > 0 ? summarize(g, results) : {}),
        status: failed ? "failed" : done ? "done" : "running",
      });
    },
    [id],
  );
  return <PaperView graph={graph} live={live} onSnapshot={onSnapshot} />;
}
