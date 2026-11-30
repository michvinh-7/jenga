import { beforeEach, expect, test, vi } from "vitest";
import {
  DEFAULT_SETTINGS,
  loadSettings,
  saveSettings,
  settingsHeaders,
  testConnection,
  validateSettings,
  type Settings,
} from "../lib/settings";
import { createApiSource } from "../lib/source";

const gem: Settings = { ...DEFAULT_SETTINGS, provider: "gemini", apiKey: "AIzaSy-example-0123456789" };

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
});

test("the site's own key sends no headers at all", () => {
  expect(settingsHeaders(DEFAULT_SETTINGS)).toEqual({});
  expect(settingsHeaders({ ...DEFAULT_SETTINGS, apiKey: "ignored-because-default-0123" })).toEqual({});
});

test("own key sends provider, key and only the settings that were filled in", () => {
  expect(settingsHeaders(gem)).toEqual({ "X-Topple-Provider": "gemini", "X-Topple-Key": gem.apiKey });
  const full = settingsHeaders({
    ...gem, extractModel: " gemini-3.5-flash ", gradeModel: "gemini-3.1-pro-preview", runBudget: "0.5", maxGradedLinks: "40", contact: "me@example.org",
  });
  expect(full).toMatchObject({
    "X-Topple-Extract-Model": "gemini-3.5-flash",
    "X-Topple-Grade-Model": "gemini-3.1-pro-preview",
    "X-Topple-Run-Budget": "0.5",
    "X-Topple-Max-Graded-Links": "40",
    "X-Topple-Contact": "me@example.org",
  });
});

test("validation mirrors the server's checks", () => {
  expect(validateSettings(DEFAULT_SETTINGS)).toBeNull();
  expect(validateSettings(gem)).toBeNull();
  expect(validateSettings({ ...gem, apiKey: "short" })).toMatch(/API key/);
  expect(validateSettings({ ...gem, gradeModel: "bad model!" })).toMatch(/Grading model/);
  expect(validateSettings({ ...gem, runBudget: "0" })).toMatch(/Spend limit/);
  expect(validateSettings({ ...gem, runBudget: "51" })).toMatch(/Spend limit/);
  expect(validateSettings({ ...gem, maxGradedLinks: "1.5" })).toMatch(/whole number/);
  expect(validateSettings({ ...gem, contact: "nope" })).toMatch(/contact email/);
});

test("the key lives in sessionStorage unless the visitor asks to remember it", () => {
  saveSettings(gem);
  expect(localStorage.getItem("topple.settings")).not.toContain(gem.apiKey);
  expect(localStorage.getItem("topple.settings.key")).toBeNull();
  expect(sessionStorage.getItem("topple.settings.key")).toBe(gem.apiKey);
  expect(loadSettings()).toMatchObject({ provider: "gemini", apiKey: gem.apiKey, remember: false });

  saveSettings({ ...gem, remember: true });
  expect(localStorage.getItem("topple.settings.key")).toBe(gem.apiKey);
  expect(sessionStorage.getItem("topple.settings.key")).toBeNull();
  expect(loadSettings().apiKey).toBe(gem.apiKey);
});

test("a corrupt stored value falls back to defaults", () => {
  localStorage.setItem("topple.settings", "{not json");
  expect(loadSettings()).toEqual(DEFAULT_SETTINGS);
});

test("test connection reports the provider's answer and never throws", async () => {
  const ok = vi.fn().mockResolvedValue(new Response(JSON.stringify({ ok: true, model: "gemini-3.5-flash" }), { status: 200 }));
  expect(await testConnection("https://api.test/", gem, ok as unknown as typeof fetch)).toEqual({
    ok: true, message: "Connected to Gemini with gemini-3.5-flash.",
  });
  const [url, init] = ok.mock.calls[0];
  expect(url).toBe("https://api.test/settings/test");
  expect((init as RequestInit).headers).toMatchObject({ "X-Topple-Key": gem.apiKey });

  const bad = vi.fn().mockResolvedValue(new Response(JSON.stringify({ ok: false, message: "Gemini answered HTTP 401" }), { status: 200 }));
  expect(await testConnection("https://api.test", gem, bad as unknown as typeof fetch)).toEqual({ ok: false, message: "Gemini answered HTTP 401" });
  const rejected = vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: "That API key doesn't look right" }), { status: 400 }));
  expect((await testConnection("https://api.test", gem, rejected as unknown as typeof fetch)).message).toBe("That API key doesn't look right");
  const down = vi.fn().mockRejectedValue(new TypeError("fetch failed"));
  expect((await testConnection("https://api.test", gem, down as unknown as typeof fetch)).ok).toBe(false);
  const local = vi.fn();
  expect((await testConnection("https://api.test", { ...gem, apiKey: "x" }, local as unknown as typeof fetch)).message).toMatch(/API key/);
  expect(local).not.toHaveBeenCalled();
});

test("uploads carry the visitor's settings headers, and none when they use the site's key", async () => {
  const f = vi.fn().mockImplementation(async () => new Response(JSON.stringify({ id: "p_1" }), { status: 200 }));
  const withKey = createApiSource("https://api.test", { fetch: f as unknown as typeof fetch, headers: () => settingsHeaders(gem) });
  await withKey.upload({ doi: "10.1/x" });
  expect((f.mock.calls[0][1] as RequestInit).headers).toMatchObject({ "Content-Type": "application/json", "X-Topple-Key": gem.apiKey });
  const without = createApiSource("https://api.test", { fetch: f as unknown as typeof fetch, headers: () => settingsHeaders(DEFAULT_SETTINGS) });
  await without.upload({ doi: "10.1/x" });
  expect(JSON.stringify((f.mock.calls[1][1] as RequestInit).headers)).not.toContain("X-Topple");
});
