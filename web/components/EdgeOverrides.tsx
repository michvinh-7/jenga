"use client";

import { useState } from "react";
import { Button } from "./ui/button";
import type { Edge, GraphNode, Override, Verdict } from "@topple/core";

const VERDICTS: [Verdict, string][] = [
  ["supported", "Supported"],
  ["partly", "Partly"],
  ["contradicted", "Contradicted"],
  ["cant_verify", "Can't verify"],
];

export interface EdgeOverridesProps {
  edge: Edge;
  source: GraphNode | undefined;
  onApply(ops: Override[]): void;
}

/** Override options for one incoming edge row in the card. */
export default function EdgeOverrides({ edge, source, onApply }: EdgeOverridesProps) {
  const [choosing, setChoosing] = useState(false);
  const pair: [string, string] = [edge.from, edge.to];
  return (
    <div className="edge-overrides mt-2 flex flex-wrap gap-2">
      {source?.layer === "citation" && (
        <>
          <Button onClick={() => setChoosing(!choosing)}>
            Change verdict
          </Button>
          {choosing &&
            VERDICTS.map(([verdict, label]) => (
              <Button
                key={verdict}
                type="button"
                onClick={() => {
                  onApply([{ op: "set_verdict", by: "user", edge: pair, verdict }]);
                  setChoosing(false);
                }}
              >
                {label}
              </Button>
            ))}
        </>
      )}
      <Button
        type="button"
        onClick={() =>
          onApply([{ op: "set_role", by: "user", edge: pair, role: edge.role === "central" ? "context" : "central" }])
        }
      >
        {edge.role === "central" ? "Make context" : "Make central"}
      </Button>
      <Button onClick={() => onApply([{ op: "delete_edge", by: "user", edge: pair }])}>
        Delete link
      </Button>
    </div>
  );
}
