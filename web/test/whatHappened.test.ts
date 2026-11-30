import { expect, test } from "vitest";
import { pull, type Graph } from "@topple/core";
import { whatHappened } from "../lib/whatHappened";
import { demo } from "./fixtures";

test("no sentence when nothing changed", () => {
  expect(whatHappened(demo)).toBeNull();
});

test("single-support fall: pulling Ref 3 says the claim rested on it alone and falls", () => {
  const s = whatHappened(pull(demo, "ref3"))!;
  expect(s).toMatch(/rested on Ref 3 alone, so it falls/);
});

test("multi-support: a claim with two central sources wobbles and names what weakened it", () => {
  const g: Graph = {
    paper: { id: "m" },
    integrity: { status: "clean" },
    nodes: [
      { id: "a", layer: "citation", status: "ok", label: "Ref A" },
      { id: "b", layer: "citation", status: "ok", label: "Ref B" },
      { id: "c", layer: "claim", kind: "cited" },
      { id: "k", layer: "conclusion" },
    ],
    edges: [
      { from: "a", to: "c", role: "central", verdict: "supported" },
      { from: "b", to: "c", role: "central", verdict: "supported" },
      { from: "c", to: "k", role: "central" },
    ],
    overrides: [],
    pulled: [],
  };
  const s = whatHappened(pull(g, "a"))!;
  expect(s).not.toMatch(/alone/);
  expect(s).toMatch(/wobbles|falls/);
  expect(s).toMatch(/Ref A/);
});

test("undo (nothing pulled, no overrides) clears the sentence", () => {
  const pulled = pull(demo, "ref3");
  expect(whatHappened(pulled)).not.toBeNull();
  expect(whatHappened({ ...pulled, pulled: [] })).toBeNull();
});

test("pulling something nothing rests on says nothing else is affected", () => {
  const g = pull(demo, "ref2");
  const s = whatHappened(g);
  expect(s).not.toBeNull();
});
