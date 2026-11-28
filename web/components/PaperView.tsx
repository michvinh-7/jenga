"use client";

import { useState } from "react";
import type { Graph } from "@jenga/core";
import { useTower } from "../lib/towerState";
import Tower from "./Tower";

export default function PaperView({ graph }: { graph: Graph }) {
  const tower = useTower(graph);
  const [selected, setSelected] = useState<string | null>(null);
  return (
    <Tower
      state={tower}
      selected={selected}
      onSelect={setSelected}
      onPull={(id) => tower.dispatch({ type: "pull", id })}
    />
  );
}
