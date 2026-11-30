import type { BlockResult, Graph, Layer } from "@topple/core";

export const LAYER_WIDTH = 960;
export const BLOCK_H = 44;
export const GAP = 8;
export const PER_ROW = 12;
export const MAX_CITATION_ROWS = 2;
export const MAX_BLOCK_W = 160;
/** Free space under every citation row, so a citation sliding down (motion.ts SLIDE_DOWN) touches nothing. */
export const SLIDE_BAND = BLOCK_H * 0.5;
export const SLAB_H = 28;

/** Phone layout: 4 narrow blocks per row, a little taller so a tap target stays at least 44 px once scaled to ~334 px. */
export const COMPACT = { perRow: 4, blockW: 82, blockH: 48, maxCitationRows: 4, chipW: 120 } as const;
export const COMPACT_WIDTH = COMPACT.perRow * COMPACT.blockW + (COMPACT.perRow - 1) * GAP;

export interface BlockBox { id: string; layer: Layer; x: number; y: number; w: number; h: number }
export interface TowerLayout {
  blocks: BlockBox[];
  /** The "+N more" chip; `ids` are the hidden citations in rank order. */
  overflow: { count: number; ids: string[]; x: number; y: number; w: number; h: number } | null;
  slab: { y: number; h: number };
  width: number;
  /** Full drawing height, slab included. */
  height: number;
  /** True for the phone layout (the tower then drops its row labels). */
  compact?: boolean;
}

export interface LayoutInput {
  /** Scores from @topple/core; used only to rank which citations stay visible when some must be hidden. */
  results?: Record<string, BlockResult>;
  pinned?: Iterable<string>;
  /** Phone layout. Default output is unchanged when this is off. */
  compact?: boolean;
}

/** Top to bottom: conclusions, claims, citations (+ overflow chip). */
const ORDER: Layer[] = ["conclusion", "claim", "citation"];

/**
 * When citations overflow, rank them so the ones that matter stay on screen: fallen, then wobbling,
 * then pulled, pinned or excluded, then the rest. Stable within each group (node order).
 */
function rankCitations(g: Graph, ids: string[], { results = {}, pinned = [] }: LayoutInput): string[] {
  const pulled = new Set(g.pulled ?? []);
  const pins = new Set(pinned);
  const excluded = new Set(g.nodes.filter((n) => n.excluded).map((n) => n.id));
  const rank = (id: string) => {
    const state = results[id]?.state;
    if (state === "fallen") return 0;
    if (state === "wobbling") return 1;
    if (pulled.has(id) || pins.has(id) || excluded.has(id) || state === "excluded") return 2;
    return 3;
  };
  return ids.map((id, i) => ({ id, i, r: rank(id) })).sort((a, b) => a.r - b.r || a.i - b.i).map((x) => x.id);
}

export function layoutTower(g: Graph, input: LayoutInput = {}): TowerLayout {
  const compact = input.compact === true;
  const perRow = compact ? COMPACT.perRow : PER_ROW;
  const blockH = compact ? COMPACT.blockH : BLOCK_H;
  const slideBand = blockH * 0.5;
  const layerWidth = compact ? COMPACT_WIDTH : LAYER_WIDTH;
  const blocks: BlockBox[] = [];
  let overflow: TowerLayout["overflow"] = null;
  let y = 0;
  let bottom = 0;
  let first = true;

  for (const layer of ORDER) {
    let ids = g.nodes.filter(n => n.layer === layer).map(n => n.id);
    if (ids.length === 0) continue;
    const citation = layer === "citation";
    const cap = citation ? perRow * (compact ? COMPACT.maxCitationRows : MAX_CITATION_ROWS) : ids.length;
    // Rank only when something must be hidden, so a small tower never reorders when a block is pulled.
    if (ids.length > cap) ids = rankCitations(g, ids, input);
    const shown = ids.slice(0, cap);
    const hidden = ids.slice(cap);
    if (!first) y += 2 * GAP;
    first = false;

    for (let i = 0; i < shown.length; i += perRow) {
      if (i > 0) y += GAP;
      const row = shown.slice(i, i + perRow);
      const n = row.length;
      const w = compact ? COMPACT.blockW : Math.min(MAX_BLOCK_W, (LAYER_WIDTH - (n - 1) * GAP) / n);
      const x0 = (layerWidth - (n * w + (n - 1) * GAP)) / 2;
      row.forEach((id, k) => blocks.push({ id, layer, x: x0 + k * (w + GAP), y, w, h: blockH }));
      bottom = y + blockH + (citation ? slideBand : 0);
      y = bottom;
    }

    if (hidden.length > 0) {
      y += GAP;
      const chipW = compact ? COMPACT.chipW : MAX_BLOCK_W;
      overflow = { count: hidden.length, ids: hidden, x: (layerWidth - chipW) / 2, y, w: chipW, h: blockH };
      bottom = y + blockH;
      y = bottom;
    }
  }
  const slabY = bottom + 2 * GAP;
  return { blocks, overflow, slab: { y: slabY, h: SLAB_H }, width: layerWidth, height: slabY + SLAB_H, ...(compact ? { compact: true } : {}) };
}
