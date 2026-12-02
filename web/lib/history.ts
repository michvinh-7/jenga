import { applyOverrides, type BlockResult, type Graph } from "@topple/core";
import { tally, tallyCaption } from "./tally";

export type HistorySource = "pdf" | "text" | "doi";
export type HistoryStatus = "running" | "done" | "failed";

export interface HistoryEntry {
  id: string;
  title: string;
  source: HistorySource;
  /** ms since the epoch: when the check was started from this device. */
  createdAt: number;
  status: HistoryStatus;
  /** One-line summary of the result, e.g. "4 sources · 1 retracted". Only set once there are results. */
  summary?: string;
  /** Conclusions that wobble or fall, and how many there are. */
  atRisk?: number;
  conclusions?: number;
}

const KEY = "topple.history";
export const MAX_ENTRIES = 50;
/** The server deletes papers after this many days (RETENTION_DAYS), so older entries may no longer open. */
export const RETENTION_DAYS = 7;

const isObj = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);
const num = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

/** One stored entry, or null if its shape is wrong (a bad entry is dropped, never shown half-broken). */
function parseEntry(raw: unknown): HistoryEntry | null {
  if (!isObj(raw) || typeof raw.id !== "string" || !raw.id || typeof raw.title !== "string" || !num(raw.createdAt)) return null;
  if (raw.source !== "pdf" && raw.source !== "text" && raw.source !== "doi") return null;
  if (raw.status !== "running" && raw.status !== "done" && raw.status !== "failed") return null;
  const e: HistoryEntry = { id: raw.id, title: raw.title.slice(0, 200), source: raw.source, createdAt: raw.createdAt, status: raw.status };
  if (typeof raw.summary === "string") e.summary = raw.summary.slice(0, 300);
  if (num(raw.atRisk) && num(raw.conclusions)) {
    e.atRisk = raw.atRisk;
    e.conclusions = raw.conclusions;
  }
  return e;
}

function storage(): Storage | null {
  if (typeof window === "undefined") return null;
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

/** Newest first. Empty on a server render, in a private window, or when the stored value is corrupt. */
export function loadHistory(): HistoryEntry[] {
  const s = storage();
  if (!s) return [];
  try {
    const raw: unknown = JSON.parse(s.getItem(KEY) ?? "[]");
    if (!Array.isArray(raw)) return [];
    return raw.map(parseEntry).filter((e): e is HistoryEntry => e !== null).sort((a, b) => b.createdAt - a.createdAt);
  } catch {
    return [];
  }
}

function save(entries: HistoryEntry[]): void {
  try {
    storage()?.setItem(KEY, JSON.stringify(entries.slice(0, MAX_ENTRIES)));
    window.dispatchEvent(new Event("topple-history"));
  } catch {
    // Storage full or blocked: history is a convenience, never an error.
  }
}

/** Add a check, or refresh one already there (same id keeps its original start time). Keeps the newest MAX_ENTRIES. */
export function recordPaper(entry: HistoryEntry): void {
  const rest = loadHistory().filter((e) => e.id !== entry.id);
  const prev = loadHistory().find((e) => e.id === entry.id);
  save([{ ...entry, createdAt: prev?.createdAt ?? entry.createdAt }, ...rest].sort((a, b) => b.createdAt - a.createdAt));
}

/** Change fields of an entry that exists; does nothing for an id that isn't there (e.g. a paper opened from a shared link). */
export function updatePaper(id: string, patch: Partial<Omit<HistoryEntry, "id" | "createdAt">>): void {
  const all = loadHistory();
  if (!all.some((e) => e.id === id)) return;
  save(all.map((e) => (e.id === id ? { ...e, ...patch } : e)));
}

export function removePaper(id: string): void {
  save(loadHistory().filter((e) => e.id !== id));
}

export function clearHistory(): void {
  save([]);
}

/** Title and one-line summary for a finished check, from the graph after overrides and its scores. */
export function summarize(graph: Graph, results: Record<string, BlockResult>): Pick<HistoryEntry, "summary" | "atRisk" | "conclusions"> {
  const t = tally(applyOverrides(graph).graph, results);
  return { summary: tallyCaption(t), atRisk: t.conclusionsAtRisk, conclusions: t.conclusions };
}

export function paperTitle(graph: Graph): string | null {
  const t = graph.paper.title;
  return typeof t === "string" && t.trim() ? t.trim() : null;
}

/** True when the server has probably deleted the paper by now. */
export function maybeExpired(entry: HistoryEntry, now: number = Date.now()): boolean {
  return now - entry.createdAt > RETENTION_DAYS * 24 * 3600 * 1000;
}
