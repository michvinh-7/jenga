import type { Graph } from "@topple/core";
import { whatHappened } from "../lib/whatHappened";

/** After a pull or override: what it did, and a reminder that the paper itself is untouched. Renders nothing when nothing changed. */
export default function WhatHappened({ graph }: { graph: Graph }) {
  const sentence = whatHappened(graph);
  if (sentence === null) return null;
  return (
    <div role="status" className="what-happened border-0 border-l-4 border-solid border-accent py-1 pl-4">
      <p className="m-0 font-semibold">{sentence}</p>
      <p className="m-0 mt-1 text-sm text-muted">This is a what-if. The paper is unchanged.</p>
    </div>
  );
}
