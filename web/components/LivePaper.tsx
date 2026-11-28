"use client";

import { useMemo } from "react";
import { emptyGraph } from "../lib/events";
import { createApiSource } from "../lib/source";
import PaperView from "./PaperView";

export default function LivePaper({ apiUrl, id }: { apiUrl: string; id: string }) {
  const graph = useMemo(() => emptyGraph(id), [id]);
  const live = useMemo(() => ({ source: createApiSource(apiUrl), paperId: id }), [apiUrl, id]);
  return <PaperView graph={graph} live={live} />;
}
