export type Provider = "default" | "anthropic" | "gemini";

export interface Settings {
  provider: Provider;
  /** The visitor's own key. Kept in this browser only (see saveSettings), sent per request, never to our database. */
  apiKey: string;
  extractModel: string;
  gradeModel: string;
  /** USD one check may spend grading (empty = the site's default). */
  runBudget: string;
  /** Most links graded in one check (empty = the site's default). */
  maxGradedLinks: string;
  /** Email for the OpenAlex/Crossref polite pool (empty = the site's default). */
  contact: string;
  /** Keep the key on this device (localStorage) instead of until the tab closes (sessionStorage). */
  remember: boolean;
}

export const DEFAULT_SETTINGS: Settings = {
  provider: "default",
  apiKey: "",
  extractModel: "",
  gradeModel: "",
  runBudget: "",
  maxGradedLinks: "",
  contact: "",
  remember: false,
};

/** Suggested model names. Free text is allowed too: providers add models faster than this list changes. */
export const MODEL_PRESETS: Record<Exclude<Provider, "default">, string[]> = {
  anthropic: ["claude-sonnet-5-5", "claude-opus-5-5"],
  gemini: ["gemini-3.5-flash", "gemini-3.1-pro-preview"],
};

const KEY = "topple.settings";
const SECRET = "topple.settings.key";
const MAX_BUDGET = 50;

function store(remember: boolean): Storage | null {
  if (typeof window === "undefined") return null;
  try {
    return remember ? window.localStorage : window.sessionStorage;
  } catch {
    return null;
  }
}

export function loadSettings(): Settings {
  if (typeof window === "undefined") return DEFAULT_SETTINGS;
  try {
    const raw = window.localStorage.getItem(KEY);
    const parsed: Partial<Settings> = raw ? JSON.parse(raw) : {};
    const remember = parsed.remember === true;
    const apiKey = store(remember)?.getItem(SECRET) ?? "";
    const provider = parsed.provider === "anthropic" || parsed.provider === "gemini" ? parsed.provider : "default";
    const str = (v: unknown) => (typeof v === "string" ? v : "");
    return {
      provider,
      apiKey,
      extractModel: str(parsed.extractModel),
      gradeModel: str(parsed.gradeModel),
      runBudget: str(parsed.runBudget),
      maxGradedLinks: str(parsed.maxGradedLinks),
      contact: str(parsed.contact),
      remember,
    };
  } catch {
    return DEFAULT_SETTINGS;
  }
}

/** Everything but the key goes to localStorage; the key goes to localStorage only if the visitor chose to remember it. */
export function saveSettings(s: Settings): void {
  if (typeof window === "undefined") return;
  const { apiKey, ...rest } = s;
  window.localStorage.setItem(KEY, JSON.stringify(rest));
  window.localStorage.removeItem(SECRET);
  window.sessionStorage.removeItem(SECRET);
  if (apiKey) store(s.remember)?.setItem(SECRET, apiKey);
}

export function clearSettings(): void {
  if (typeof window === "undefined") return;
  window.localStorage.removeItem(KEY);
  window.localStorage.removeItem(SECRET);
  window.sessionStorage.removeItem(SECRET);
}

/** What is wrong with the form, in plain words, or null. Mirrors the server's checks so mistakes show before a request. */
export function validateSettings(s: Settings): string | null {
  if (s.provider === "default") return null;
  if (!/^[\x21-\x7e]{8,300}$/.test(s.apiKey.trim())) return "Paste your API key (no spaces).";
  for (const [label, v] of [["Extraction model", s.extractModel], ["Grading model", s.gradeModel]] as const) {
    if (v.trim() && !/^[A-Za-z0-9][A-Za-z0-9._:-]{0,79}$/.test(v.trim())) return `${label} doesn't look like a model name.`;
  }
  if (s.runBudget.trim()) {
    const n = Number(s.runBudget);
    if (!(n > 0 && n <= MAX_BUDGET)) return `Spend limit must be more than 0 and at most ${MAX_BUDGET} USD.`;
  }
  if (s.maxGradedLinks.trim()) {
    const n = Number(s.maxGradedLinks);
    if (!Number.isInteger(n) || n < 1) return "Graded links must be a whole number, 1 or more.";
  }
  if (s.contact.trim() && !/^[^@\s<>"',;]{1,64}@[^@\s<>"',;]{1,120}\.[^@\s<>"',;]{2,20}$/.test(s.contact.trim())) {
    return "That contact email doesn't look right.";
  }
  return null;
}

/** Request headers for the pipeline. Empty for the site's default, so nothing about a visitor is sent unless they chose to. */
export function settingsHeaders(s: Settings): Record<string, string> {
  if (s.provider === "default" || !s.apiKey.trim()) return {};
  const h: Record<string, string> = { "X-Topple-Provider": s.provider, "X-Topple-Key": s.apiKey.trim() };
  const put = (name: string, v: string) => {
    if (v.trim()) h[name] = v.trim();
  };
  put("X-Topple-Extract-Model", s.extractModel);
  put("X-Topple-Grade-Model", s.gradeModel);
  put("X-Topple-Run-Budget", s.runBudget);
  put("X-Topple-Max-Graded-Links", s.maxGradedLinks);
  put("X-Topple-Contact", s.contact);
  return h;
}

export interface TestResult {
  ok: boolean;
  message: string;
}

/** Ask the pipeline to make one tiny call with these settings. Never throws. */
export async function testConnection(apiUrl: string, s: Settings, doFetch: typeof fetch = fetch): Promise<TestResult> {
  const problem = validateSettings(s);
  if (problem) return { ok: false, message: problem };
  if (s.provider === "default") return { ok: true, message: "Using the site's own key. Nothing to test." };
  try {
    const res = await doFetch(`${apiUrl.replace(/\/$/, "")}/settings/test`, { method: "POST", headers: settingsHeaders(s) });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) return { ok: false, message: typeof body?.detail === "string" ? body.detail : `HTTP ${res.status}` };
    if (body?.ok === true) return { ok: true, message: `Connected to ${s.provider === "gemini" ? "Gemini" : "Anthropic"} with ${body.model}.` };
    return { ok: false, message: typeof body?.message === "string" ? body.message : "The provider didn't accept that key or model." };
  } catch {
    return { ok: false, message: "Couldn't reach the Topple API." };
  }
}
