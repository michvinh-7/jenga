import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, test } from "vitest";
import Ajv2020 from "ajv/dist/2020";
import {
  OverrideError, applyOverrides, computeStability, pull, restore, sinkingSources, stateFor,
  type Graph, type State,
} from "../src/index";

const root = join(dirname(fileURLToPath(import.meta.url)), "../..");
const fixDir = join(root, "fixtures/towers");
const schema = JSON.parse(readFileSync(join(root, "contract/graph.schema.json"), "utf8"));
const ajv = new Ajv2020({ strict: false });
const validate = ajv.compile(schema);
type Expected = Record<string, { score: number | null; state: State }>;
const load = (f: string) =>
  JSON.parse(readFileSync(join(fixDir, f), "utf8")) as { graph: Graph; expected: Expected };
const fixtureFiles = readdirSync(fixDir).filter((f) => f.endsWith(".json")).sort();

describe("fixtures", () => {
  for (const f of fixtureFiles) {
    test(f, () => {
      const { graph, expected } = load(f);
      expect(validate(graph), JSON.stringify(validate.errors)).toBe(true);
      const r = computeStability(graph);
      expect(Object.keys(r).sort()).toEqual(graph.nodes.map((n) => n.id).sort());
      for (const [id, e] of Object.entries(expected)) {
        expect(r[id].state, id).toBe(e.state);
        if (e.score === null) expect(r[id].score, id).toBeNull();
        else expect(r[id].score!, id).toBeCloseTo(e.score, 9);
      }
    });
  }
});

test("thresholds", () => {
  expect(stateFor(0.75)).toBe("stable");
  expect(stateFor(0.75 - 1e-12)).toBe("stable");
  expect(stateFor(0.4)).toBe("wobbling");
  expect(stateFor(0.4 - 1e-12)).toBe("wobbling");
  expect(stateFor(0.3999)).toBe("fallen");
});

test("pull then restore round-trips", () => {
  const { graph } = load("mock_tower.json");
  const ref = graph.nodes.find((n) => n.layer === "citation")!.id;
  const before = JSON.stringify(graph);
  const pulled = pull(graph, ref);
  expect(JSON.stringify(graph)).toBe(before);
  expect(pulled.pulled).toEqual([...(graph.pulled ?? []), ref]);
  expect(pull(pulled, ref).pulled).toEqual(pulled.pulled);
  expect(computeStability(pulled)[ref]).toEqual({ score: 0, state: "fallen" });
  const back = restore(pulled, ref);
  expect(back.pulled).toEqual(graph.pulled ?? []);
  expect(computeStability(back)).toEqual(computeStability(graph));
});

describe("overrides", () => {
  const base = (): Graph => load("overrides.json").graph;
  const withOps = (...ops: object[]): Graph => ({ ...base(), overrides: ops as Graph["overrides"] });

  test("input never mutated", () => {
    const g = base();
    const s = JSON.stringify(g);
    applyOverrides(g);
    expect(JSON.stringify(g)).toBe(s);
  });
  test("pin validation names the op index", () => {
    const id = base().nodes[0].id;
    const bad = (value: unknown, reason = "r") =>
      withOps({ op: "pin", by: "user", node: id, value, reason });
    expect(() => applyOverrides(bad(true))).toThrow(OverrideError);
    expect(() => applyOverrides(bad(NaN))).toThrow(/override 0/);
    expect(() => applyOverrides(bad(1.5))).toThrow(OverrideError);
    expect(() => applyOverrides(bad(0.5, "  "))).toThrow(OverrideError);
    expect(applyOverrides(bad(0.5)).pins[id]).toBe(0.5);
  });
  test("reclassify claims only", () => {
    const cit = base().nodes.find((n) => n.layer === "citation")!.id;
    expect(() =>
      applyOverrides(withOps({ op: "reclassify", by: "user", node: cit, value: "own_data" })),
    ).toThrow(OverrideError);
  });
  test("add_edge replaces existing pair at the end", () => {
    const g = base();
    const e = g.edges.find((x) => x.role === "central" && x.verdict)!;
    const r = applyOverrides({
      ...g,
      overrides: [{ op: "add_edge", by: "user", edge: [e.from, e.to], role: "context", verdict: "partly" }],
    }).graph;
    expect(r.edges.length).toBe(g.edges.length);
    expect(r.edges[r.edges.length - 1]).toMatchObject({ from: e.from, to: e.to, role: "context", verdict: "partly" });
  });
  test("claims default kind cited", () => {
    const g = base();
    const c = g.nodes.find((n) => n.layer === "claim")!;
    delete (c as { kind?: string }).kind;
    expect(applyOverrides(g).graph.nodes.find((n) => n.id === c.id)!.kind).toBe("cited");
  });
});

describe("sinkingSources", () => {
  test("mock tower", () => {
    const g = load("mock_tower.json").graph;
    const r = computeStability(g);
    expect(sinkingSources(g, r, "con2")).toEqual(["ref3"]);
    expect(sinkingSources(g, r, "con1")).toEqual(["ref3"]);
    expect(sinkingSources(g, r, "ref2")).toEqual([]);
    expect(sinkingSources(g, r, "ref3")).toEqual([]);
  });
  test("overrides tower", () => {
    const g = load("overrides.json").graph;
    const r = computeStability(g);
    expect(sinkingSources(g, r, "con1")).toEqual(["ref2"]);
    expect(sinkingSources(g, r, "con2")).toEqual(["ref3"]);
    expect(sinkingSources(g, r, "ref3")).toEqual([]);
  });
});
