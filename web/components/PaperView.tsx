"use client";

import { useEffect, useId, useState, type ReactNode } from "react";
import { applyOverrides, type BlockResult, type Graph } from "@topple/core";
import { useTower } from "../lib/towerState";
import { useLiveStream, usePersist, type Live } from "../lib/useLivePaper";
import AdjustPanel from "./AdjustPanel";
import BlockCard from "./BlockCard";
import OverrideLog from "./OverrideLog";
import ProgressStrip from "./ProgressStrip";
import Stage from "./Stage";
import WhatHappened from "./WhatHappened";
import { Button } from "./ui/button";
import Tower from "./Tower";

export default function PaperView({
  graph,
  live,
  tabs,
  caption,
  onSnapshot,
}: {
  graph: Graph;
  live?: Live;
  /** Rendered above the stage, left of the tally caption. */
  tabs?: ReactNode;
  /** Source line under the stage. */
  caption?: ReactNode;
  /** Called when the graph, scores or run status change (live mode uses it to keep the history entry current). */
  onSnapshot?(s: { graph: Graph; results: Record<string, BlockResult>; done: boolean; failed: boolean }): void;
}) {
  const { persist, saveError } = usePersist(live);
  const tower = useTower(graph, persist);
  const progress = useLiveStream(live, tower.dispatch);
  const done = progress.stages.score === "done";
  const failed = progress.error !== null;
  useEffect(() => {
    onSnapshot?.({ graph: tower.graph, results: tower.results, done, failed });
  }, [onSnapshot, tower.graph, tower.results, done, failed]);
  const reportHref = live?.source.reportUrl(live.paperId, "md") ?? null;
  const [selected, setSelected] = useState<string | null>(null);
  const [highlight, setHighlight] = useState<string[]>([]);
  const logHeading = useId();
  const overrides = tower.graph.overrides ?? [];
  const cardOpen = selected !== null && applyOverrides(tower.graph).graph.nodes.some((n) => n.id === selected);
  return (
    <div className="paper-view">
      {live && (
        <ProgressStrip
          stages={progress.stages}
          error={progress.error}
          warnings={progress.warnings + tower.dropped}
          counts={{
            sources: tower.graph.nodes.filter((n) => n.layer === "citation").length,
            claims: tower.graph.nodes.filter((n) => n.layer === "claim").length,
            conclusions: tower.graph.nodes.filter((n) => n.layer === "conclusion").length,
          }}
        />
      )}
      {saveError && <p role="alert">{saveError}</p>}
      {/* The open card shows the same error itself; show it here only when no card is open. */}
      {tower.error && !cardOpen && <p role="alert">{tower.error}</p>}
      {reportHref && (
        <p>
          <a href={reportHref}>Download report (Markdown)</a>
        </p>
      )}
      <div className="paper-main">
        <Stage
          state={tower}
          tabs={tabs}
          caption={caption}
          adjust={
            <AdjustPanel
              state={tower}
              paperId={live?.paperId ?? String(tower.graph.paper.id)}
              onAccept={(ops) => tower.dispatch({ type: "apply", ops })}
              onPreview={(changed) => setHighlight(changed ?? [])}
            />
          }
        >
          <Tower
            state={tower}
            selected={selected}
            highlight={highlight}
            onSelect={setSelected}
            onPull={(id) => tower.dispatch({ type: "pull", id })}
          />
        </Stage>
        {cardOpen && (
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
      </div>
      <div className="mt-6">
        <WhatHappened graph={tower.graph} />
      </div>
      <section aria-labelledby={logHeading} className="mt-8">
        <h2 id={logHeading} className="mb-2 mt-0 text-base font-bold [font-stretch:100%]">Override log</h2>
        <OverrideLog overrides={overrides} />
        <Button className="mt-3" disabled={overrides.length === 0} onClick={() => tower.dispatch({ type: "undo" })}>
          Undo last change
        </Button>
      </section>
    </div>
  );
}
