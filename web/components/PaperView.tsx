"use client";

import { useId, useState } from "react";
import { applyOverrides, type Graph } from "@jenga/core";
import { useTower } from "../lib/towerState";
import { useLiveStream, usePersist, type Live } from "../lib/useLivePaper";
import AdjustPanel from "./AdjustPanel";
import BlockCard from "./BlockCard";
import OverrideLog from "./OverrideLog";
import ProgressStrip from "./ProgressStrip";
import Tower from "./Tower";

export default function PaperView({ graph, live }: { graph: Graph; live?: Live }) {
  const { persist, saveError } = usePersist(live);
  const tower = useTower(graph, persist);
  const progress = useLiveStream(live, tower.dispatch);
  const reportHref = live?.source.reportUrl(live.paperId, "md") ?? null;
  const [selected, setSelected] = useState<string | null>(null);
  const [highlight, setHighlight] = useState<string[]>([]);
  const logHeading = useId();
  const overrides = tower.graph.overrides ?? [];
  return (
    <div className="paper-view">
      {live && (
        <ProgressStrip stages={progress.stages} error={progress.error} warnings={progress.warnings + tower.dropped} />
      )}
      {saveError && <p role="alert">{saveError}</p>}
      {reportHref && <a href={reportHref}>Download report (Markdown)</a>}
      <Tower
        state={tower}
        selected={selected}
        highlight={highlight}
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
      <AdjustPanel
        state={tower}
        paperId={live?.paperId ?? String(tower.graph.paper.id)}
        onAccept={(ops) => tower.dispatch({ type: "apply", ops })}
        onPreview={(changed) => setHighlight(changed ?? [])}
      />
      <section aria-labelledby={logHeading}>
        <h2 id={logHeading}>Override log</h2>
        <OverrideLog overrides={overrides} />
        <button type="button" disabled={overrides.length === 0} onClick={() => tower.dispatch({ type: "undo" })}>
          Undo last change
        </button>
      </section>
    </div>
  );
}
