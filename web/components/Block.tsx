"use client";

import type { BlockResult, GraphNode } from "@topple/core";
import { motion, useReducedMotion } from "framer-motion";
import type { BlockBox } from "../lib/layout";
import { inkFor, stateStyle } from "../lib/style";
import { useTheme } from "../lib/theme";
import { displayName } from "../lib/names";
import { motionFor } from "../lib/motion";

const CHAR_W = 7; // approximate glyph width at 12px
const PAD = 8;
const GLYPH_RESERVE = 16; // room kept free at the right edge for the status glyph

function truncate(text: string, w: number): string {
  const max = Math.max(1, Math.floor((w - 2 * PAD) / CHAR_W));
  return text.length <= max ? text : `${text.slice(0, Math.max(0, max - 1))}…`;
}

export interface BlockProps {
  box: BlockBox;
  node: GraphNode;
  result: BlockResult;
  selected: boolean;
  dimmed: boolean;
  highlighted: boolean;
  pinned?: boolean;
  pulled?: boolean;
  onSelect(id: string): void;
  onPull(id: string): void;
  onHover(id: string | null): void;
}

export default function Block({
  box,
  node,
  result,
  selected,
  dimmed,
  highlighted,
  pinned = false,
  pulled = false,
  onSelect,
  onPull,
  onHover,
}: BlockProps) {
  const { id, x, y, w, h, layer } = box;
  const theme = useTheme();
  const style = stateStyle(result.state, node.kind ?? undefined, theme);
  const full = displayName(node);
  const ownData = layer === "claim" && node.kind === "own_data";
  const textFill = inkFor(theme);
  // Colour is never the only signal: fallen also tilts and is outlined, unresolved shows "?".
  const glyph = result.state === "fallen" ? "✕" : result.state === "unresolved" ? "?" : null;
  const reducedMotion = useReducedMotion() ?? false;
  const m = motionFor(result, pulled, { layer, width: w, reducedMotion });
  const animate = m.fall
    ? { rotate: 12, y: 10, x: 0, opacity: 1, transition: { duration: 0.6 } }
    : m.rotateAmplitude > 0
      ? {
          rotate: [-m.rotateAmplitude, m.rotateAmplitude],
          x: 0,
          y: 0,
          opacity: 1,
          transition: { rotate: { repeat: Infinity, repeatType: "mirror" as const, duration: m.periodMs / 1000, ease: "easeInOut" as const } },
        }
      : { rotate: 0, x: 0, y: m.slideY, opacity: 1, transition: { duration: 0.6 } };
  const pullable = layer !== "conclusion";

  return (
    <g
      data-id={id}
      data-dimmed={dimmed ? "true" : undefined}
      data-highlight={highlighted ? "true" : undefined}
      role="button"
      tabIndex={0}
      aria-label={`${full} — ${result.state}${pinned ? ", pinned" : ""}`}
      aria-pressed={selected}
      opacity={style.opacity * (dimmed ? 0.3 : 1)}
      className="block"
      onClick={() => onSelect(id)}
      onDoubleClick={pullable ? () => onPull(id) : undefined}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onSelect(id);
        }
      }}
      onMouseEnter={() => onHover(id)}
      onMouseLeave={() => onHover(null)}
      onFocus={() => onHover(id)}
      onBlur={() => onHover(null)}
    >
      <title>{full}</title>
      <motion.g data-slide={m.slideY} initial={false} animate={animate} style={{ transformBox: "fill-box", transformOrigin: "center" }}>
      {highlighted && (
        <rect
          x={x - 3}
          y={y - 3}
          width={w + 6}
          height={h + 6}
          rx={7}
          fill="none"
          stroke="#2563eb"
          strokeWidth={3}
          strokeOpacity={0.7}
        />
      )}
      <rect x={x} y={y} width={w} height={h} rx={4} fill={style.fill} />
      {style.pattern === "hatch" && <rect x={x} y={y} width={w} height={h} rx={4} fill="url(#hatch)" />}
      {style.outline && (
        <rect x={x} y={y} width={w} height={h} rx={4} fill="none" stroke={textFill} strokeWidth={2} strokeDasharray="5 3" />
      )}
      {result.state === "fallen" && (
        <rect x={x + 1} y={y + 1} width={w - 2} height={h - 2} rx={3} fill="none" stroke={textFill} strokeWidth={2} />
      )}
      {selected && (
        <rect x={x - 1} y={y - 1} width={w + 2} height={h + 2} rx={5} fill="none" style={{ stroke: "var(--text)" }} strokeWidth={3} />
      )}
      <text x={x + PAD} y={y + (ownData ? 19 : 27)} fontSize={12} fill={textFill}>
        {truncate(full, glyph ? w - GLYPH_RESERVE : w)}
      </text>
      {glyph && (
        <text x={x + w - PAD} y={y + (ownData ? 19 : 27)} fontSize={14} fontWeight={700} textAnchor="end" fill={textFill} aria-hidden="true">
          {glyph}
        </text>
      )}
      {pinned && (
        <text x={x + w - 18} y={y + 16} fontSize={12} aria-hidden="true">
          📌
        </text>
      )}
      {ownData && (
        <text x={x + PAD} y={y + 35} fontSize={10} fontWeight={700} fill={textFill}>
          Own data
        </text>
      )}
      </motion.g>
    </g>
  );
}
