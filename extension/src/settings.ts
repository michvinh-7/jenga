// Where the extension sends text, and the visitor's own provider key (kept in this browser only).
import type { Settings } from "./api";

export const DEFAULT_SETTINGS: Settings = { apiUrl: "http://localhost:8000", provider: "", apiKey: "" };
const KEY = "settings";

/** A clean base URL (scheme + host + optional path, no trailing slash), or null if unusable. */
export function normaliseApiUrl(raw: string): string | null {
  let u: URL;
  try {
    u = new URL(raw.trim());
  } catch {
    return null;
  }
  if (u.protocol !== "http:" && u.protocol !== "https:") return null;
  if (u.search || u.hash || u.username || u.password) return null;
  return `${u.origin}${u.pathname.replace(/\/+$/, "")}`;
}

/** The host-permission pattern Chrome needs before the background can call this server. */
export function originPattern(apiUrl: string): string {
  return `${new URL(apiUrl).origin}/*`;
}

export async function loadSettings(): Promise<Settings> {
  const got = await chrome.storage.local.get(KEY);
  const s = got[KEY] as Partial<Settings> | undefined;
  return { ...DEFAULT_SETTINGS, ...(s ?? {}) };
}

export async function saveSettings(s: Settings): Promise<void> {
  await chrome.storage.local.set({ [KEY]: s });
}
