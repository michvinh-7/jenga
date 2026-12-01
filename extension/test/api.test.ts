import { describe, expect, it, vi } from "vitest";

import { CheckError, checkClaims, MAX_TEXT_CHARS, parseResponse, requestHeaders, type Settings } from "../src/api";
import { normaliseApiUrl, originPattern, resolveTheme } from "../src/settings";
import { RESPONSE, TEXT } from "./fixtures";

const S: Settings = { apiUrl: "http://localhost:8000", provider: "", apiKey: "", theme: "dark" };
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

describe("checkClaims", () => {
  it("posts the text exactly as given, so spans line up", async () => {
    const fetchImpl = vi.fn(async () => json(RESPONSE));
    const text = `  ${TEXT}\n`;
    await expect(checkClaims(S, text, fetchImpl)).resolves.toEqual(RESPONSE);
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("http://localhost:8000/claims/check");
    expect(JSON.parse(init.body as string)).toEqual({ text });
    expect((init.headers as Record<string, string>)["X-Topple-Key"]).toBeUndefined();
  });

  it("refuses empty and oversized text without calling the server", async () => {
    const fetchImpl = vi.fn();
    await expect(checkClaims(S, "   ", fetchImpl)).rejects.toThrow("Select or paste some text");
    await expect(checkClaims(S, "x".repeat(MAX_TEXT_CHARS + 1), fetchImpl)).rejects.toThrow("at most 5,000");
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it("shows the server's own message on an error", async () => {
    const fetchImpl = vi.fn(async () => json({ detail: "You've run 30 claim checks this hour — try again later" }, 429));
    await expect(checkClaims(S, TEXT, fetchImpl)).rejects.toThrow("30 claim checks");
    const bare = vi.fn(async () => new Response("oops", { status: 500 }));
    await expect(checkClaims(S, TEXT, bare)).rejects.toThrow("answered 500");
  });

  it("explains an unreachable server", async () => {
    const fetchImpl = vi.fn(async () => { throw new TypeError("Failed to fetch"); });
    await expect(checkClaims(S, TEXT, fetchImpl)).rejects.toThrow("Couldn't reach the Topple server at http://localhost:8000");
  });

  it("passes an abort through untouched", async () => {
    const fetchImpl = vi.fn(async () => { throw new DOMException("aborted", "AbortError"); });
    await expect(checkClaims(S, TEXT, fetchImpl)).rejects.toMatchObject({ name: "AbortError" });
  });

  it("rejects replies of the wrong shape", () => {
    expect(() => parseResponse({ claims: [{ id: "c1" }] })).toThrow(CheckError);
    expect(() => parseResponse(null)).toThrow(CheckError);
    expect(parseResponse({ claims: [] })).toEqual({ claims: [] });
    expect(parseResponse({ claims: [], usage: { seconds: 1.5, cost_usd: 0.01 } }).usage).toEqual({ seconds: 1.5, cost_usd: 0.01 });
    expect(parseResponse({ claims: [], usage: { seconds: "x" } }).usage).toBeUndefined();
    const bad = { ...RESPONSE.claims[0], numbers: { status: "maybe", figures: [] } };
    expect(() => parseResponse({ claims: [bad] })).toThrow(CheckError);
    const good = { ...RESPONSE.claims[0], numbers: { status: "confirmed", figures: [{ text: "45%", found_in: ["c1n1"] }] } };
    expect(parseResponse({ claims: [good] }).claims[0].numbers?.status).toBe("confirmed");
  });
});

describe("settings", () => {
  it("sends the visitor's own key only with a provider", () => {
    expect(requestHeaders({ ...S, provider: "anthropic", apiKey: " sk-1 " })).toMatchObject({
      "X-Topple-Provider": "anthropic", "X-Topple-Key": "sk-1" });
    expect(requestHeaders({ ...S, apiKey: "sk-1" })["X-Topple-Key"]).toBeUndefined();
  });

  it("normalises the server address", () => {
    expect(normaliseApiUrl(" https://api.example.com/ ")).toBe("https://api.example.com");
    expect(normaliseApiUrl("http://localhost:8000/topple//")).toBe("http://localhost:8000/topple");
    expect(normaliseApiUrl("ftp://x.org")).toBeNull();
    expect(normaliseApiUrl("https://x.org/?k=1")).toBeNull();
    expect(normaliseApiUrl("not a url")).toBeNull();
    expect(originPattern("https://api.example.com/topple")).toBe("https://api.example.com/*");
  });

  it("resolves the theme, dark unless asked otherwise", () => {
    expect(resolveTheme("dark", true)).toBe("dark");
    expect(resolveTheme("light", false)).toBe("light");
    expect(resolveTheme("system", true)).toBe("light");
    expect(resolveTheme("system", false)).toBe("dark");
    expect(resolveTheme(undefined, true)).toBe("dark");  // settings saved before themes existed
  });
});
