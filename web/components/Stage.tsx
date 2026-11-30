"use client";

import { useMemo, type ReactNode } from "react";
import { applyOverrides } from "@topple/core";
import { tally, tallyCaption } from "../lib/tally";
import type { TowerState } from "../lib/towerState";
import Legend from "./Legend";
import TallyPanel from "./TallyPanel";

const GRID = "color-mix(in srgb, var(--line) 50%, transparent)";

export default function Stage({
  state,
  tabs,
  adjust,
  caption,
  children,
}: {
  state: TowerState;
  /** Shown left of the tally caption above the stage (the example tabs on the home page). */
  tabs?: ReactNode;
  /** The bottom bar. */
  adjust?: ReactNode;
  /** Source line under the stage. */
  caption?: ReactNode;
  /** The tower. */
  children: ReactNode;
}) {
  const t = useMemo(() => tally(applyOverrides(state.graph).graph, state.results), [state.graph, state.results]);
  return (
    <div className="stage-wrap flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        {tabs ?? <span />}
        <p className="m-0 font-mono text-xs uppercase tracking-[0.06em] text-muted">{tallyCaption(t)}</p>
      </div>
      <div
        className="relative overflow-hidden rounded-xl border border-solid border-line bg-stage"
        style={{
          backgroundImage: `linear-gradient(${GRID} 1px, transparent 1px), linear-gradient(90deg, ${GRID} 1px, transparent 1px)`,
          backgroundSize: "40px 40px",
        }}
      >
        <div className="flex flex-wrap items-start justify-between gap-3 p-3 md:p-5">
          <Legend />
          <TallyPanel tally={t} className="hidden sm:block" />
        </div>
        <div className="px-3 pb-6 pt-2 md:pl-[128px] md:pr-5">{children}</div>
        {adjust && (
          <div className="stage-bar sticky bottom-0 z-10 mx-3 mb-3 pb-[env(safe-area-inset-bottom)] md:static md:mx-5 md:mb-5 md:pb-0">{adjust}</div>
        )}
      </div>
      {caption && <p className="m-0 font-mono text-xs tracking-[0.02em] text-muted">{caption}</p>}
    </div>
  );
}
