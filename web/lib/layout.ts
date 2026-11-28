import type { Graph, Layer } from "@jenga/core";

export const LAYER_WIDTH = 960;
export const BLOCK_H = 44;
export const GAP = 8;
export const PER_ROW = 12;
export const MAX_CITATION_ROWS = 2;
export const MAX_BLOCK_W = 160;

export interface BlockBox { id: string; layer: Layer; x: number; y: number; w: number; h: number }
export interface TowerLayout {
  blocks: BlockBox[];
  overflow: { count: number; x: number; y: number } | null;
  width: number;
  height: number;
}

/** Top to bottom: conclusions, claims, citations (+ overflow chip). */
const ORDER: Layer[] = ["conclusion", "claim", "citation"];

export function layoutTower(g: Graph): TowerLayout {
  const blocks: BlockBox[] = [];
  let overflow: TowerLayout["overflow"] = null;
  let y = 0;
  let bottom = 0;
  let first = true;

  for (const layer of ORDER) {
    const ids = g.nodes.filter(n => n.layer === layer).map(n => n.id);
    if (ids.length === 0) continue;
    const cap = layer === "citation" ? PER_ROW * MAX_CITATION_ROWS : ids.length;
    const shown = ids.slice(0, cap);
    const left = ids.length - shown.length;
    if (!first) y += 2 * GAP;
    first = false;

    for (let i = 0; i < shown.length; i += PER_ROW) {
      if (i > 0) y += GAP;
      const row = shown.slice(i, i + PER_ROW);
      const n = row.length;
      const w = Math.min(MAX_BLOCK_W, (LAYER_WIDTH - (n - 1) * GAP) / n);
      const x0 = (LAYER_WIDTH - (n * w + (n - 1) * GAP)) / 2;
      row.forEach((id, k) => blocks.push({ id, layer, x: x0 + k * (w + GAP), y, w, h: BLOCK_H }));
      bottom = y + BLOCK_H;
      y = bottom;
    }

    if (left > 0) {
      y += GAP;
      overflow = { count: left, x: (LAYER_WIDTH - MAX_BLOCK_W) / 2, y };
      bottom = y + BLOCK_H;
      y = bottom;
    }
  }
  return { blocks, overflow, width: LAYER_WIDTH, height: bottom };
}
