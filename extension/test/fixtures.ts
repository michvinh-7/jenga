import type { CheckResponse, ClaimResult } from "../src/api";

export const TEXT =
  "AI tutoring improves exam scores in adults (Smith 2020). Studies show the treatment improved outcomes. I think this is exciting.";
export const NAMED = "AI tutoring improves exam scores in adults (Smith 2020).";
export const UNCITED = "Studies show the treatment improved outcomes.";

const span = (s: string): [number, number] => {
  const i = TEXT.indexOf(s);
  return [i, i + s.length];
};

export function namedClaim(over: Partial<ClaimResult> = {}): ClaimResult {
  return {
    id: "c1", text: NAMED, span: span(NAMED), verdict: "supported", state: "stable", score: 1,
    origins: { c1n1: "named" },
    graph: {
      paper: { id: "c1", title: NAMED }, integrity: {}, model: "claude-sonnet-5-5",
      nodes: [
        { id: "c1n1", layer: "citation", label: "Smith 2020", status: "ok", doi: "10.1000/a", health: 1 },
        { id: "c1", layer: "claim", text: NAMED, kind: "cited" },
      ],
      edges: [{ from: "c1n1", to: "c1", role: "central", verdict: "supported",
        evidence: { quote: "Tutoring raised exam scores.", source: "abstract", reason: "Says so." } }],
      stability: { c1n1: 1, c1: 1 },
    },
    ...over,
  };
}

export function uncitedClaim(over: Partial<ClaimResult> = {}): ClaimResult {
  return {
    id: "c2", text: UNCITED, span: span(UNCITED), verdict: "shaky", state: "wobbling", score: 0.5,
    origins: { c2f1: "found", c2f2: "found" },
    graph: {
      paper: { id: "c2", title: UNCITED }, integrity: {}, model: "claude-sonnet-5-5",
      nodes: [
        { id: "c2f1", layer: "citation", label: "Lee 2021", status: "ok", doi: "10.5000/x", health: 1 },
        { id: "c2f2", layer: "citation", label: "Kim 2019", status: "ok", doi: "10.5000/y", health: 1 },
        { id: "c2", layer: "claim", text: UNCITED, kind: "cited" },
      ],
      edges: [
        { from: "c2f1", to: "c2", role: "context", verdict: "supported", evidence: { quote: "It helped.", source: "abstract" } },
        { from: "c2f2", to: "c2", role: "context", verdict: "contradicted", evidence: { quote: "It did not help.", source: "abstract" } },
      ],
      stability: { c2f1: 1, c2f2: 1, c2: 0.5 },
    },
    ...over,
  };
}

export const RESPONSE: CheckResponse = { claims: [namedClaim(), uncitedClaim()] };
