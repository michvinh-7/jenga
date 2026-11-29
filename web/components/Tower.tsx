"use client";

import { useId, useMemo, useState } from "react";
import { applyOverrides } from "@jenga/core";
import { layoutTower } from "../lib/layout";
import { displayName } from "../lib/names";
import type { TowerState } from "../lib/towerState";
import Block from "./Block";

export interface TowerProps {
  state: TowerState;
  selected: string | null;
  highlight?: string[];
  onSelect(id: string): void;
  onPull(id: string): void;
}

/** The block, everything it rests on, and everything resting on it (directional, transitive). */
function supportPath(edges: { from: string; to: string }[], id: string): Set<string> {
  const set = new Set([id]);
  const walk = (start: string, next: (e: { from: string; to: string }) => [string, string]) => {
    const stack = [start];
    while (stack.length) {
      const cur = stack.pop()!;
      for (const e of edges) {
        const [a, b] = next(e);
        if (a === cur && !set.has(b)) {
          set.add(b);
          stack.push(b);
        }
      }
    }
  };
  walk(id, (e) => [e.to, e.from]); // what it rests on
  walk(id, (e) => [e.from, e.to]); // what rests on it
  return set;
}

function hiddenCount(integrity: Record<string, unknown>): number | null {
  const hidden = Array.isArray(integrity.hidden_text) ? integrity.hidden_text.length : 0;
  const status = integrity.status;
  const bad = (status !== undefined && status !== null && status !== "clean") || hidden > 0;
  return bad ? hidden : null;
}

export default function Tower({ state, selected, highlight = [], onSelect, onPull }: TowerProps) {
  const [hover, setHover] = useState<string | null>(null);
  const [listOpen, setListOpen] = useState(false);
  const listId = useId();
  // One applied view (reclassify, exclude, edge ops) drives colours, labels, edges and pins.
  const applied = useMemo(() => applyOverrides(state.graph), [state.graph]);
  const nodes = useMemo(() => new Map(applied.graph.nodes.map((n) => [n.id, n])), [applied]);
  const edges = applied.graph.edges;
  const pinned = useMemo(() => new Set(Object.keys(applied.pins)), [applied]);
  const layout = useMemo(
    () => layoutTower(applied.graph, { results: state.results, pinned }),
    [applied, state.results, pinned],
  );
  const pulledIds = useMemo(() => new Set(state.graph.pulled ?? []), [state.graph]);
  const lit = useMemo(() => (hover ? supportPath(edges, hover) : null), [edges, hover]);
  const marked = useMemo(() => new Set(highlight), [highlight]);

  const hidden = hiddenCount(state.graph.integrity);
  const cracked = hidden !== null;
  const slabY = layout.slab.y;
  const slabH = layout.slab.h;
  const height = layout.height;
  const overflow = layout.overflow;
  const toggleList = () => setListOpen((o) => !o);
  const crack = `M${layout.width * 0.3} ${slabY} l12 ${slabH * 0.4} l-9 ${slabH * 0.25} l14 ${slabH * 0.35} M${layout.width * 0.7} ${slabY} l-10 ${slabH * 0.5} l11 ${slabH * 0.5}`;

  return (
    <div className="tower">
      {cracked && (
        <p role="alert" className="integrity-alert">
          Hidden text found in this document — it is shown for review and never changes any score.
          {hidden > 0 ? ` (${hidden} found)` : ""}
        </p>
      )}
      <svg
        width={layout.width}
        height={height}
        viewBox={`0 0 ${layout.width} ${height}`}
        role="group"
        aria-label="Evidence tower"
      >
        <defs>
          {/* Hatch stripes use the theme's stripe colour; the base grey comes from stateStyle. */}
          <pattern id="hatch" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <line x1="0" y1="0" x2="0" y2="8" style={{ stroke: "var(--block-unscored-stripe)" }} strokeWidth="3" />
          </pattern>
        </defs>
        {layout.blocks.map((box) => {
          const node = nodes.get(box.id);
          const result = state.results[box.id];
          if (!node || !result) return null;
          return (
            <Block
              key={box.id}
              box={box}
              node={node}
              result={result}
              selected={selected === box.id}
              dimmed={lit !== null && !lit.has(box.id)}
              highlighted={marked.has(box.id)}
              pinned={pinned.has(box.id)}
              pulled={pulledIds.has(box.id)}
              onSelect={onSelect}
              onPull={onPull}
              onHover={setHover}
            />
          );
        })}
        {overflow && (
          <g
            role="button"
            tabIndex={0}
            aria-label={`+${overflow.count} more`}
            aria-expanded={listOpen}
            aria-controls={listOpen ? listId : undefined}
            className="overflow-chip"
            onClick={toggleList}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                toggleList();
              }
            }}
          >
            <rect x={overflow.x} y={overflow.y} width={overflow.w} height={overflow.h} rx={4} fill="#f1f3f4" stroke="#8a8f96" />
            <text x={overflow.x + overflow.w / 2} y={overflow.y + 27} fontSize={13} fill="#3c4043" textAnchor="middle">
              {`+${overflow.count} more`}
            </text>
          </g>
        )}
        <g data-testid="slab" data-cracked={cracked ? "true" : "false"}>
          <rect x={0} y={slabY} width={layout.width} height={slabH} rx={3} fill="#c9ccd1" stroke="#8a8f96" />
          {cracked && <path d={crack} fill="none" stroke="#3c4043" strokeWidth={2} strokeLinejoin="bevel" />}
        </g>
      </svg>
      {overflow && listOpen && (
        <ul id={listId} className="overflow-list" aria-label="Hidden citations">
          {overflow.ids.map((id) => (
            <li key={id}>
              <button
                type="button"
                onClick={() => {
                  setListOpen(false);
                  onSelect(id);
                }}
              >
                {`${displayName(nodes.get(id), id)} — ${state.results[id]?.state ?? "unknown"}`}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
