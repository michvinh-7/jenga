// @vitest-environment jsdom
// A cited source nobody could look up must not hide under "Supported" earned by other papers.
import { describe, expect, it } from "vitest";

import type { ClaimResult } from "../src/api";
import { renderState } from "../src/render";
import { namedClaim, uncitedClaim } from "./fixtures";

/** The text cited something that couldn't be looked up, so Topple searched and found support elsewhere. */
function unlooked(cited = 1, verdict: ClaimResult["verdict"] = "supported"): ClaimResult {
  const c = uncitedClaim({ verdict });
  for (let i = 1; i <= cited; i++) {
    c.origins[`c2n${i}`] = "named";
    c.graph.nodes.push({ id: `c2n${i}`, layer: "citation", label: `Harrington ${i}`, status: "unresolved" });
    c.graph.edges.push({ from: `c2n${i}`, to: "c2", role: "context", verdict: "cant_verify" });
  }
  return c;
}

const card = (c: ClaimResult) => {
  const r = document.createElement("main");
  renderState(r, { status: "done", text: "x", tabId: 1, runId: 1, result: { claims: [c] } });
  return r;
};
const note = (c: ClaimResult) => card(c).querySelector(".citation-note");

describe("a cited source that couldn't be looked up", () => {
  it("is called out right under the claim, saying the evidence is from other papers", () => {
    const n = note(unlooked())!;
    expect(n.textContent).toBe(
      "⚠ Topple couldn't look up the source your text cites. The evidence below comes from other papers it found, so check that source yourself.");
    expect(n.getAttribute("role")).toBe("note");
    expect(n.previousElementSibling?.className).toBe("claim-text");
    expect(n.textContent).not.toMatch(/fake|invented|fabricated/i);
  });

  it("speaks of sources when there are several", () => {
    expect(note(unlooked(2))!.textContent).toContain("couldn't look up the sources your text cites");
    expect(note(unlooked(2))!.textContent).toContain("check those sources yourself");
  });

  it("shows whatever the verdict from the other papers is", () => {
    for (const v of ["shaky", "unsupported", "unverified"] as const) expect(note(unlooked(1, v))).not.toBeNull();
  });

  it("stays away when the cited source was found, or nothing was cited", () => {
    expect(note(namedClaim())).toBeNull();
    expect(note(uncitedClaim())).toBeNull();
  });

  it("stays away when there is no other evidence to be mistaken for it", () => {
    const c = unlooked(1, "unverified");
    c.graph.edges = c.graph.edges.filter((e) => e.from === "c2n1");
    expect(note(c)).toBeNull();
  });
});
