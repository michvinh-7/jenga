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

export interface BlockBox { id: string; layer: Layer; x: number; y: number; w: number; h: number }
export interface TowerLayout {
  blocks: BlockBox[];
  /** The "+N more" chip; `ids` are the hidden citations in rank order. */
  overflow: { count: number; ids: string[]; x: number; y: number; w: number; h: number } | null;
  slab: { y: number; h: number };
  width: number;
  /** Full drawing height, slab included. */
  height: number;
}

export interface LayoutInput {
  /** Scores from @topple/core; used only to rank which citations stay visible when some must be hidden. */
  results?: Record<string, BlockResult>;
  pinned?: Iterable<string>;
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
  const blocks: BlockBox[] = [];
  let overflow: TowerLayout["overflow"] = null;
  let y = 0;
  let bottom = 0;
  let first = true;

  for (const layer of ORDER) {
    let ids = g.nodes.filter(n => n.layer === layer).map(n => n.id);
    if (ids.length === 0) continue;
    const citation = layer === "citation";
    const cap = citation ? PER_ROW * MAX_CITATION_ROWS : ids.length;
    // Rank only when something must be hidden, so a small tower never reorders when a block is pulled.
    if (ids.length > cap) ids = rankCitations(g, ids, input);
    const shown = ids.slice(0, cap);
    const hidden = ids.slice(cap);
    if (!first) y += 2 * GAP;
    first = false;

    for (let i = 0; i < shown.length; i += PER_ROW) {
      if (i > 0) y += GAP;
      const row = shown.slice(i, i + PER_ROW);
      const n = row.length;
      const w = Math.min(MAX_BLOCK_W, (LAYER_WIDTH - (n - 1) * GAP) / n);
      const x0 = (LAYER_WIDTH - (n * w + (n - 1) * GAP)) / 2;
      row.forEach((id, k) => blocks.push({ id, layer, x: x0 + k * (w + GAP), y, w, h: BLOCK_H }));
      bottom = y + BLOCK_H + (citation ? SLIDE_BAND : 0);
      y = bottom;
    }

    if (hidden.length > 0) {
      y += GAP;
      overflow = { count: hidden.length, ids: hidden, x: (LAYER_WIDTH - MAX_BLOCK_W) / 2, y, w: MAX_BLOCK_W, h: BLOCK_H };
      bottom = y + BLOCK_H;
      y = bottom;
    }
  }
  const slabY = bottom + 2 * GAP;
  return { blocks, overflow, slab: { y: slabY, h: SLAB_H }, width: LAYER_WIDTH, height: slabY + SLAB_H };
}
