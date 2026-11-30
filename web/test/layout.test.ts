import { expect, test } from "vitest";
import { computeStability, pull, type Graph } from "@topple/core";
import { BLOCK_H, GAP, LAYER_WIDTH, layoutTower, SLIDE_BAND, type BlockBox } from "../lib/layout";
import { motionFor } from "../lib/motion";
import { big, demo } from "./fixtures";

type Rect = { x: number; y: number; w: number; h: number };
const overlaps = (a: Rect, b: Rect) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

function noOverlap(blocks: Rect[]): boolean {
  for (let i = 0; i < blocks.length; i++)
    for (let j = i + 1; j < blocks.length; j++) if (overlaps(blocks[i], blocks[j])) return false;
  return true;
}

const scored = (g: Graph) => layoutTower(g, { results: computeStability(g) });
const citations = (blocks: BlockBox[]) => blocks.filter((b) => b.layer === "citation").map((b) => b.id);

test("mock tower: three layers, conclusions on top", () => {
  const L = layoutTower(demo);
  const y = (id: string) => L.blocks.find(b => b.id === id)!.y;
  expect(y("con1")).toBeLessThan(y("claimB"));
  expect(y("claimB")).toBeLessThan(y("ref2"));
});
test("rows centered and capped at 160px", () => {
  const L = layoutTower(demo);
  const b = L.blocks.find(b => b.id === "ref2")!;
  expect(b.w).toBe(160);
  const row = L.blocks.filter(r => r.layer === "citation");
  const left = Math.min(...row.map(r => r.x));
  const right = Math.max(...row.map(r => r.x + r.w));
  expect(left).toBeCloseTo(LAYER_WIDTH - right);
  expect(L.width).toBe(LAYER_WIDTH);
  expect(L.overflow).toBeNull();
});
test("big paper wraps citations to 2 rows plus overflow, with a slide band under each citation row", () => {
  const L = layoutTower(big(60, 120, 10));
  expect(L.blocks.filter(b => b.layer === "citation")).toHaveLength(24);
  expect(L.overflow!.count).toBe(36);
  expect(L.overflow!.ids).toHaveLength(36);
  const lowest = Math.max(...L.blocks.map(b => b.y + b.h));
  expect(L.overflow!.y).toBe(lowest + SLIDE_BAND + GAP);
  expect(L.overflow!.h).toBe(BLOCK_H);
  expect(L.slab.y).toBeGreaterThanOrEqual(L.overflow!.y + L.overflow!.h + GAP);
  expect(L.height).toBe(L.slab.y + L.slab.h);
});
test("no overlaps and fits 960px", () => {
  const L = layoutTower(big(60, 120, 10));
  expect(noOverlap(L.blocks)).toBe(true);
  expect(Math.max(...L.blocks.map(b => b.x + b.w))).toBeLessThanOrEqual(960);
  expect(Math.min(...L.blocks.map(b => b.x))).toBeGreaterThanOrEqual(0);
});
test("exactly 24 citations: no overflow", () => {
  const L = layoutTower(big(24, 5, 2));
  expect(L.blocks.filter(b => b.layer === "citation")).toHaveLength(24);
  expect(L.overflow).toBeNull();
});
test("13 claims wrap into rows of 12 and 1", () => {
  const L = layoutTower(big(3, 13, 1));
  const ys = [...new Set(L.blocks.filter(b => b.layer === "claim").map(b => b.y))].sort((a, b) => a - b);
  expect(ys).toHaveLength(2);
  const count = (y: number) => L.blocks.filter(b => b.layer === "claim" && b.y === y).length;
  expect([count(ys[0]), count(ys[1])]).toEqual([12, 1]);
  const lone = L.blocks.find(b => b.layer === "claim" && b.y === ys[1])!;
  expect(lone.w).toBe(160);
  expect(lone.x).toBe((LAYER_WIDTH - 160) / 2);
});
test("empty layer takes no space", () => {
  const g = { ...demo, nodes: demo.nodes.filter(n => n.layer !== "conclusion"), edges: [] };
  const L = layoutTower(g);
  expect(Math.min(...L.blocks.map(b => b.y))).toBe(0);
});

test("pulled and fallen citations slide down without touching any block, the chip or the slab", () => {
  const g0 = big(60, 120, 10);
  const firstRowY = Math.min(...scored(g0).blocks.filter((b) => b.layer === "citation").map((b) => b.y));
  const firstRow = scored(g0).blocks.filter((b) => b.layer === "citation" && b.y === firstRowY).map((b) => b.id);
  expect(firstRow).toHaveLength(12);
  const g = firstRow.reduce(pull, g0);
  const results = computeStability(g);
  const L = layoutTower(g, { results });
  const pulled = new Set(g.pulled);
  let slid = 0;
  const finals = L.blocks.map((b) => {
    const m = motionFor(results[b.id], pulled.has(b.id), { layer: b.layer, width: b.w });
    if (m.slideY > 0) slid++;
    return { ...b, y: b.y + m.slideY };
  });
  expect(slid).toBeGreaterThanOrEqual(12);
  const chip = L.overflow!;
  const slab = { x: 0, y: L.slab.y, w: L.width, h: L.slab.h };
  expect(noOverlap([...finals, chip, slab])).toBe(true);
  for (const b of finals) {
    expect(b.x).toBeGreaterThanOrEqual(0);
    expect(b.x + b.w).toBeLessThanOrEqual(L.width);
    expect(b.y).toBeGreaterThanOrEqual(0);
    expect(b.y + b.h).toBeLessThanOrEqual(L.height);
  }
});

test("overflow keeps fallen, then wobbling citations on screen, in node order within each group", () => {
  const g = big(60, 120, 10);
  const results = computeStability(g);
  const L = layoutTower(g, { results });
  const shown = citations(L.blocks);
  const fallen = g.nodes.filter((n) => n.layer === "citation" && results[n.id].state === "fallen").map((n) => n.id);
  const wobbling = g.nodes.filter((n) => n.layer === "citation" && results[n.id].state === "wobbling").map((n) => n.id);
  expect(fallen.length).toBeGreaterThan(0);
  expect(shown).toEqual([...fallen, ...wobbling].slice(0, 24));
  expect(L.overflow!.ids).not.toContain("r5"); // retracted
  for (const id of fallen) expect(L.overflow!.ids).not.toContain(id);
});

test("a pulled, pinned or excluded citation is ranked ahead of plain ones", () => {
  const base = big(30, 30, 3); // 5 fallen + 10 wobbling + 15 ok: 6 ok ones overflow
  const g: Graph = {
    ...base,
    overrides: [
      { op: "pin", by: "user", node: "r28", value: 1, reason: "checked" },
      { op: "exclude", by: "user", node: "r24" },
    ],
  };
  const pinned = new Set(["r28"]);
  const L = layoutTower(g, { results: computeStability(g), pinned });
  const shown = citations(L.blocks);
  expect(shown).toContain("r28");
  expect(shown).toContain("r24");
  expect(L.overflow!.ids).toContain("r25");
  const plain = layoutTower(base, { results: computeStability(base) });
  expect(plain.overflow!.ids).toEqual(expect.arrayContaining(["r24", "r28"]));
});

test("citations that all fit keep node order (no jump when one is pulled)", () => {
  // ref3 is retracted (fallen) and ref2 is ok: ranking would swap them, but nothing is hidden.
  expect(citations(layoutTower(demo, { results: computeStability(demo) }).blocks)).toEqual(["ref2", "ref3"]);
});

// ---- compact (phone) layout ----
const compact = (g: Graph) => layoutTower(g, { results: computeStability(g), compact: true });

test("compact: 4 blocks per row, 82 px wide, no row labels flag, default layout untouched", () => {
  const L = compact(big(3, 13, 1));
  expect(L.compact).toBe(true);
  const claimRows = new Set(L.blocks.filter((b) => b.layer === "claim").map((b) => b.y));
  expect(claimRows.size).toBe(4); // 13 claims -> 4+4+4+1
  for (const b of L.blocks) expect(b.w).toBe(82);
  expect(Math.max(...L.blocks.map((b) => b.x + b.w))).toBeLessThanOrEqual(L.width);
  expect(Math.min(...L.blocks.map((b) => b.x))).toBeGreaterThanOrEqual(0);
  expect(layoutTower(demo).compact).toBeFalsy();
  expect(layoutTower(demo).width).toBe(LAYER_WIDTH);
});

test("compact: never overlaps, every node is reachable (shown or in the overflow list)", () => {
  const g = big(60, 120, 10);
  const L = compact(g);
  const slab = { x: 0, y: L.slab.y, w: L.width, h: L.slab.h };
  expect(noOverlap([...L.blocks, ...(L.overflow ? [L.overflow] : []), slab])).toBe(true);
  const reachable = new Set([...L.blocks.map((b) => b.id), ...(L.overflow?.ids ?? [])]);
  expect(reachable.size).toBe(g.nodes.length);
  expect(L.height).toBe(L.slab.y + L.slab.h);
});

test("compact: slid citations still touch nothing", () => {
  const g0 = big(30, 30, 3);
  const first = compact(g0).blocks.filter((b) => b.layer === "citation").slice(0, 4).map((b) => b.id);
  const g = first.reduce(pull, g0);
  const results = computeStability(g);
  const L = layoutTower(g, { results, compact: true });
  const pulled = new Set(g.pulled);
  const finals = L.blocks.map((b) => ({ ...b, y: b.y + motionFor(results[b.id], pulled.has(b.id), { layer: b.layer, width: b.w }).slideY }));
  const slab = { x: 0, y: L.slab.y, w: L.width, h: L.slab.h };
  expect(noOverlap([...finals, ...(L.overflow ? [L.overflow] : []), slab])).toBe(true);
});

test("compact: tap targets are at least 44 px at a 390 px viewport, text at least 11 px", () => {
  const L = compact(demo);
  const available = 390 - 2 * 16 - 2 * 12; // page and stage padding
  const scale = Math.min(1, available / L.width);
  for (const b of L.blocks) expect(b.h * scale).toBeGreaterThanOrEqual(44);
  expect(12 * scale).toBeGreaterThanOrEqual(11);
  if (L.overflow) expect(L.overflow.h * scale).toBeGreaterThanOrEqual(44);
});
