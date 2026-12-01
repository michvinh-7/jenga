// @vitest-environment jsdom
import { describe, expect, it } from "vitest";

import { doiHref, numbersNote, renderState, sourcesOf, summary } from "../src/render";
import { namedClaim, RESPONSE, uncitedClaim } from "./fixtures";

const root = () => document.createElement("main");

describe("renderState", () => {
  it("shows a hint when idle and a message when checking or failed", () => {
    const r = root();
    renderState(r, { status: "idle" });
    expect(r.textContent).toContain("Check claims with Topple");
    renderState(r, { status: "checking", text: "x", tabId: null, runId: 1 });
    expect(r.textContent).toContain("Checking claims");
    renderState(r, { status: "error", text: "x", tabId: null, runId: 1, message: "Server down" });
    expect(r.querySelector(".error")?.textContent).toBe("Server down");
  });

  it("renders one card per claim with verdict, sources, quotes and origins", () => {
    const r = root();
    renderState(r, { status: "done", text: "x", tabId: 1, runId: 1, result: RESPONSE }, "c2");
    const cards = r.querySelectorAll("article.claim");
    expect(cards).toHaveLength(2);
    expect(cards[0].querySelector(".badge")?.textContent).toBe("Supported");
    expect(cards[0].querySelector(".origin")?.textContent).toBe("Cited in your text");
    expect(cards[0].querySelector(".quote")?.textContent).toBe("Tutoring raised exam scores.");
    const link = cards[0].querySelector("a.source-name") as HTMLAnchorElement;
    expect(link.href).toBe("https://doi.org/10.1000/a");
    expect(link.rel).toBe("noopener noreferrer");
    expect(cards[1].classList.contains("focused")).toBe(true);
    expect([...cards[1].querySelectorAll(".edge-verdict")].map((e) => e.textContent)).toEqual(["Supports the claim", "Contradicts it"]);
    expect(r.querySelector(".status-line")?.textContent).toBe("2 claims: 1 supported, 1 shaky.");
  });

  it("never interprets page or model text as HTML", () => {
    const evil = namedClaim({ text: '<img src=x onerror="alert(1)">' });
    evil.graph.edges[0].evidence = { quote: "<script>alert(1)</script>" };
    const r = root();
    renderState(r, { status: "done", text: "x", tabId: 1, runId: 1, result: { claims: [evil] } });
    expect(r.querySelector("img, script")).toBeNull();
    expect(r.querySelector(".claim-text")?.textContent).toBe('<img src=x onerror="alert(1)">');
  });

  it("explains a claim with no evidence at all", () => {
    const bare = uncitedClaim({ verdict: "unverified", state: "floating", score: null, origins: {} });
    bare.graph.nodes = bare.graph.nodes.filter((n) => n.layer === "claim");
    bare.graph.edges = [];
    const r = root();
    renderState(r, { status: "done", text: "x", tabId: 1, runId: 1, result: { claims: [bare] } });
    expect(r.querySelector(".empty")?.textContent).toContain("found no related papers");
    expect(r.querySelector(".badge")?.textContent).toBe("Couldn't verify");
  });
});

describe("helpers", () => {
  it("lists named sources before found ones", () => {
    const c = uncitedClaim({ origins: { c2f1: "found", c2f2: "named" } });
    expect(sourcesOf(c).map((s) => s.node.id)).toEqual(["c2f2", "c2f1"]);
  });

  it("links only DOI-shaped strings", () => {
    expect(doiHref("10.1000/x<y")).toBe("https://doi.org/10.1000/x%3Cy");
    expect(doiHref("10.1000/a b")).toBeNull();
    expect(doiHref("javascript:alert(1)")).toBeNull();
    expect(doiHref(null)).toBeNull();
  });

  it("summarises an empty result", () => {
    expect(summary([])).toBe("No checkable claims found in this text.");
  });

  it("says why the page wasn't highlighted", () => {
    const r = document.createElement("main");
    renderState(r, { status: "done", text: "x", tabId: 1, runId: 1, result: RESPONSE, highlight: "editable" });
    expect(r.querySelector(".highlight-note")?.textContent).toContain("No highlights inside editors");
  });

  it("shows the search query and the check's time", () => {
    const r = document.createElement("main");
    const c = { ...RESPONSE.claims[1], query: "treatment outcomes adults" };
    renderState(r, { status: "done", text: "x", tabId: 1, runId: 1, result: { claims: [c], usage: { seconds: 12.34, cost_usd: 0.02 } } });
    expect(r.querySelector(".search-note")?.textContent).toBe("Topple searched for papers on \u201ctreatment outcomes adults\u201d");
    expect(r.querySelector(".status-line")?.textContent).toBe("1 claim: 1 shaky. Checked in 12.3 s.");
  });

  it("warns when a figure isn't in any backing abstract, and names where confirmed ones are", () => {
    const warn = uncitedClaim({ numbers: { status: "unconfirmed", figures: [{ text: "45%", found_in: [] }, { text: "300", found_in: ["c2f1"] }] } });
    const ok = uncitedClaim({ numbers: { status: "confirmed", figures: [{ text: "45%", found_in: ["c2f1"] }] } });
    const none = uncitedClaim({ numbers: { status: "no_support", figures: [{ text: "45%", found_in: [] }] } });
    expect(numbersNote(warn)).toBe("\u26a0 \u201c45%\u201d isn't in any abstract that backs this claim. The figure may be invented or misquoted.");
    expect(numbersNote(ok)).toBe("\u201c45%\u201d appears in Lee 2021.");
    expect(numbersNote(none)).toBeNull();
    expect(numbersNote(namedClaim())).toBeNull();
    const r = document.createElement("main");
    renderState(r, { status: "done", text: "x", tabId: 1, runId: 1, result: { claims: [warn] } });
    expect(r.querySelector(".numbers-unconfirmed")?.textContent).toContain("isn't in any abstract");
  });

  it("doesn't say a missing source 'doesn't settle it'", () => {
    const c = namedClaim();
    c.graph.nodes[0].status = "not_found";
    c.graph.edges[0] = { from: "c1n1", to: "c1", role: "central", verdict: "cant_verify", evidence: null };
    const r = document.createElement("main");
    renderState(r, { status: "done", text: "x", tabId: 1, runId: 1, result: { claims: [c] } });
    expect(r.querySelector(".status")?.textContent).toBe("Not found in any registry");
    expect(r.querySelector(".edge-verdict")).toBeNull();
  });
});
