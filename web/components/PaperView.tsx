"use client";

import { useState } from "react";
import { applyOverrides, type Graph } from "@jenga/core";
import { useTower } from "../lib/towerState";
import BlockCard from "./BlockCard";
import OverrideLog from "./OverrideLog";
import Tower from "./Tower";

export default function PaperView({ graph }: { graph: Graph }) {
  const tower = useTower(graph);
  const [selected, setSelected] = useState<string | null>(null);
  return (
    <div className="paper-view">
      <Tower
        state={tower}
        selected={selected}
        onSelect={setSelected}
        onPull={(id) => tower.dispatch({ type: "pull", id })}
      />
      {selected && applyOverrides(tower.graph).graph.nodes.some((n) => n.id === selected) && (
        <BlockCard
          state={tower}
          id={selected}
          sinking={tower.sinking(selected)}
          onPull={(id) => tower.dispatch({ type: "pull", id })}
          onRestore={(id) => tower.dispatch({ type: "restore", id })}
          onClose={() => setSelected(null)}
          onApply={(ops) => tower.dispatch({ type: "apply", ops })}
        />
      )}
      <section>
        <h2>Override log</h2>
        <OverrideLog overrides={tower.graph.overrides ?? []} />
      </section>
    </div>
  );
}
