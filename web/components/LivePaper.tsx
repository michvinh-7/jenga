"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { emptyGraph } from "../lib/events";
import { createApiSource } from "../lib/source";
import { loadHistory, paperTitle, summarize, updatePaper } from "../lib/history";
import { PAGE_TITLE, PAPER_HEADING } from "../lib/styles";
import PaperView from "./PaperView";

export default function LivePaper({ apiUrl, id }: { apiUrl: string; id: string }) {
  const graph = useMemo(() => emptyGraph(id), [id]);
  const live = useMemo(() => ({ source: createApiSource(apiUrl), paperId: id }), [apiUrl, id]);
  const [title, setTitle] = useState<string | null>(null);
  // Until the server sends the paper, show what this device's history calls it (browser only, so after mount).
  useEffect(() => {
    const kept = loadHistory().find((e) => e.id === id)?.title;
    if (kept) setTitle((t) => t ?? kept);
  }, [id]);
  // Keep this device's history entry current: the title once the paper is read, a summary once it is scored.
  const onSnapshot = useCallback(
    ({ graph: g, results, done, failed }: Parameters<NonNullable<React.ComponentProps<typeof PaperView>["onSnapshot"]>>[0]) => {
      if (g.nodes.length === 0 && !failed) return;
      const title = paperTitle(g);
      if (title) setTitle(title);
      updatePaper(id, {
        ...(title ? { title } : {}),
        ...(g.nodes.length > 0 ? summarize(g, results) : {}),
        status: failed ? "failed" : done ? "done" : "running",
      });
    },
    [id],
  );
  return (
    <>
      <h1 className={`${title ? PAPER_HEADING : PAGE_TITLE} [overflow-wrap:anywhere]`}>{title ?? "Paper"}</h1>
      <p className="mb-4 mt-0 font-mono text-sm text-muted [overflow-wrap:anywhere]">{id}</p>
      <PaperView graph={graph} live={live} onSnapshot={onSnapshot} />
    </>
  );
}
