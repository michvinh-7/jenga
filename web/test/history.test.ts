import { beforeEach, expect, test } from "vitest";
import { computeStability } from "@topple/core";
import {
  clearHistory,
  loadHistory,
  MAX_ENTRIES,
  maybeExpired,
  paperTitle,
  recordPaper,
  removePaper,
  summarize,
  updatePaper,
  type HistoryEntry,
} from "../lib/history";
import { demo } from "./fixtures";

const entry = (id: string, createdAt = 1000, extra: Partial<HistoryEntry> = {}): HistoryEntry => ({
  id, title: `Paper ${id}`, source: "text", createdAt, status: "running", ...extra,
});

beforeEach(() => localStorage.clear());

test("starts empty and survives a corrupt or wrongly shaped value", () => {
  expect(loadHistory()).toEqual([]);
  localStorage.setItem("topple.history", "{not json");
  expect(loadHistory()).toEqual([]);
  localStorage.setItem("topple.history", JSON.stringify({ not: "an array" }));
  expect(loadHistory()).toEqual([]);
  localStorage.setItem("topple.history", JSON.stringify([entry("ok"), { id: 5 }, { ...entry("bad"), status: "weird" }, null]));
  expect(loadHistory().map((e) => e.id)).toEqual(["ok"]); // bad entries are dropped, good ones kept
});

test("newest first; recording the same id again updates it and keeps its start time", () => {
  recordPaper(entry("a", 1000));
  recordPaper(entry("b", 2000));
  expect(loadHistory().map((e) => e.id)).toEqual(["b", "a"]);
  recordPaper(entry("a", 9999, { title: "Renamed" }));
  const all = loadHistory();
  expect(all).toHaveLength(2);
  expect(all.find((e) => e.id === "a")).toMatchObject({ title: "Renamed", createdAt: 1000 });
});

test("keeps only the newest MAX_ENTRIES", () => {
  for (let i = 0; i < MAX_ENTRIES + 5; i++) recordPaper(entry(`p${i}`, i));
  const all = loadHistory();
  expect(all).toHaveLength(MAX_ENTRIES);
  expect(all[0].id).toBe(`p${MAX_ENTRIES + 4}`);
  expect(all.some((e) => e.id === "p0")).toBe(false);
});

test("update changes an entry that exists and ignores one that doesn't", () => {
  recordPaper(entry("a"));
  updatePaper("a", { status: "done", title: "Real title" });
  updatePaper("ghost", { status: "done" });
  expect(loadHistory()).toHaveLength(1);
  expect(loadHistory()[0]).toMatchObject({ status: "done", title: "Real title" });
});

test("remove and clear", () => {
  recordPaper(entry("a", 1));
  recordPaper(entry("b", 2));
  removePaper("a");
  expect(loadHistory().map((e) => e.id)).toEqual(["b"]);
  clearHistory();
  expect(loadHistory()).toEqual([]);
});

test("a result is summarised in the tally's own words, and the title comes from the paper", () => {
  const s = summarize(demo, computeStability(demo));
  expect(s.summary).toBe("2 sources · 1 retracted");
  expect(s).toMatchObject({ atRisk: 2, conclusions: 2 });
  expect(paperTitle(demo)).toBe("Sample tower (demo)");
  expect(paperTitle({ ...demo, paper: { id: "x" } })).toBeNull();
});

test("entries older than the server's retention are flagged as possibly expired", () => {
  const now = Date.UTC(2026, 11, 10);
  expect(maybeExpired(entry("a", now - 6 * 86400000), now)).toBe(false);
  expect(maybeExpired(entry("a", now - 8 * 86400000), now)).toBe(true);
});
