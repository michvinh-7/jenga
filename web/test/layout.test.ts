import { expect, test } from "vitest";
import { BLOCK_H, GAP, LAYER_WIDTH, layoutTower, type BlockBox } from "../lib/layout";
import { big, demo } from "./fixtures";

function noOverlap(blocks: BlockBox[]): boolean {
  for (let i = 0; i < blocks.length; i++)
    for (let j = i + 1; j < blocks.length; j++) {
      const a = blocks[i], b = blocks[j];
      if (a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h) return false;
    }
  return true;
}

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
test("big paper wraps citations to 2 rows plus overflow", () => {
  const L = layoutTower(big(60, 120, 10));
  expect(L.blocks.filter(b => b.layer === "citation")).toHaveLength(24);
  expect(L.overflow!.count).toBe(36);
  const lowest = Math.max(...L.blocks.map(b => b.y + b.h));
  expect(L.overflow!.y).toBe(lowest + GAP);
  expect(L.height).toBe(L.overflow!.y + BLOCK_H);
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
