// Finished checks, kept in this browser only so they can be reopened without running (or paying) again.
// What people check may be private, so nothing here is sent anywhere.
import type { CheckResponse } from "./api";

export interface HistoryEntry {
  id: string;
  at: number;
  text: string;
  result: CheckResponse;
}

/** The part of chrome.storage.local this needs. */
export interface Area {
  get: (key: string) => Promise<Record<string, unknown>>;
  set: (items: Record<string, unknown>) => Promise<void>;
  remove: (key: string) => Promise<void>;
}

export const HISTORY_KEY = "history";
export const MAX_HISTORY = 20;
const SNIPPET_CHARS = 90;

const isEntry = (e: unknown): e is HistoryEntry => {
  const x = e as Partial<HistoryEntry> | null;
  return !!x && typeof x.id === "string" && typeof x.at === "number" && typeof x.text === "string" &&
    Array.isArray(x.result?.claims);
};

export async function loadHistory(area: Area): Promise<HistoryEntry[]> {
  const raw = (await area.get(HISTORY_KEY))[HISTORY_KEY];
  return Array.isArray(raw) ? raw.filter(isEntry) : [];
}

// Writes read the list first, so they take turns.
let turn: Promise<unknown> = Promise.resolve();
function change(area: Area, edit: (list: HistoryEntry[]) => HistoryEntry[]): Promise<void> {
  const next = turn.then(async () => area.set({ [HISTORY_KEY]: edit(await loadHistory(area)) }));
  turn = next.catch(() => undefined);
  return next;
}

let made = 0;

/** Never throws: failing to remember a check must not spoil the check. */
export async function saveCheck(area: Area, text: string, result: CheckResponse, at: number): Promise<void> {
  if (result.claims.length === 0) return;
  const entry: HistoryEntry = { id: `${at.toString(36)}-${(++made).toString(36)}`, at, text, result };
  try {
    await change(area, (list) => [entry, ...list.filter((e) => e.text !== text)].slice(0, MAX_HISTORY));
  } catch {
    // storage full or unavailable
  }
}

export const deleteCheck = (area: Area, id: string) => change(area, (list) => list.filter((e) => e.id !== id));

export async function clearHistory(area: Area): Promise<void> {
  await turn;
  await area.remove(HISTORY_KEY);
}

export function snippet(text: string): string {
  const line = text.replace(/\s+/g, " ").trim();
  return line.length <= SNIPPET_CHARS ? line : `${line.slice(0, SNIPPET_CHARS).trimEnd()}…`;
}

export function when(at: number): string {
  return new Date(at).toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}
