// Where the extension sends text, and the visitor's own provider key (kept in this browser only).
import type { Settings, Theme } from "./api";

// Dark by default, like the web app.
export const DEFAULT_SETTINGS: Settings = { apiUrl: "http://localhost:8000", provider: "", apiKey: "", theme: "dark" };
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

/** "system" follows the browser; the page itself only ever gets "dark" or "light". */
export function resolveTheme(theme: Theme | undefined, prefersLight: boolean): "dark" | "light" {
  if (theme === "system") return prefersLight ? "light" : "dark";
  return theme === "light" ? "light" : "dark";
}

/** Keep this page's data-theme in step with Settings and, for "system", with the OS. */
export function followTheme(doc: Document): void {
  const media = window.matchMedia("(prefers-color-scheme: light)");
  let theme: Theme = DEFAULT_SETTINGS.theme;
  const apply = () => { doc.documentElement.dataset.theme = resolveTheme(theme, media.matches); };
  apply();
  void loadSettings().then((s) => { theme = s.theme; apply(); });
  media.addEventListener("change", apply);
  chrome.storage.local.onChanged.addListener((changes) => {
    const next = (changes[KEY]?.newValue as Partial<Settings> | undefined)?.theme;
    if (next) { theme = next; apply(); }
  });
}
