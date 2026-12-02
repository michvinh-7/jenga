"use client";

import { useMemo, type ReactNode } from "react";
import { applyOverrides } from "@topple/core";
import { tally, tallyCaption } from "../lib/tally";
import type { TowerState } from "../lib/towerState";
import Legend from "./Legend";
import TallyPanel from "./TallyPanel";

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
    <div className="stage-wrap flex flex-col">
      <div className={`flex flex-col-reverse gap-x-4 gap-y-1 sm:flex-row sm:items-end sm:justify-between ${tabs ? "" : "pb-2"}`}>
        {tabs ?? <span />}
        <p className="m-0 text-[15px] tabular-nums text-muted sm:pb-2.5">{tallyCaption(t)}</p>
      </div>
      <div className={`relative border border-solid border-line bg-stage ${tabs ? "rounded-b-lg rounded-tr-lg" : "rounded-lg"}`}>
        <div className="flex items-start justify-between gap-6 px-3.5 pt-3.5 md:px-5 md:pt-4">
          <Legend />
          <TallyPanel tally={t} className="hidden sm:block" />
        </div>
        <div className="px-3 pb-5 pt-6 md:pl-[148px] md:pr-5 md:pt-8">{children}</div>
        {adjust && <div className="stage-bar">{adjust}</div>}
      </div>
      {caption && <p className="m-0 mt-2.5 text-[13px] text-muted">{caption}</p>}
    </div>
  );
}
