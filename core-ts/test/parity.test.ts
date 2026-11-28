import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, test } from "vitest";
import Ajv2020 from "ajv/dist/2020";
import {
  GraphError, OverrideError, applyOverrides, computeStability, pull, restore, sinkingSources, stateFor,
  type Graph, type State,
} from "../src/index";

const root = join(dirname(fileURLToPath(import.meta.url)), "../..");
const fixDir = join(root, "fixtures/towers");
const schema = JSON.parse(readFileSync(join(root, "contract/graph.schema.json"), "utf8"));
const ajv = new Ajv2020({ strict: false });
const validate = ajv.compile(schema);
type Expected = Record<string, { score: number | null; state: State }>;
const load = (f: string) =>
  JSON.parse(readFileSync(join(fixDir, f), "utf8")) as {
    graph: Graph;
    expected: Expected;
    expected_sinking?: Record<string, string[]>;
  };
const fixtureFiles = readdirSync(fixDir).filter((f) => f.endsWith(".json")).sort();
const rejectFiles = readdirSync(join(fixDir, "reject")).filter((f) => f.endsWith(".json")).sort();
const isContractError = (err: unknown) => err instanceof GraphError || err instanceof OverrideError;

describe("fixtures", () => {
  for (const f of fixtureFiles) {
    test(f, () => {
      const { graph, expected, expected_sinking: sinking = {} } = load(f);
      expect(validate(graph), JSON.stringify(validate.errors)).toBe(true);
      const r = computeStability(graph);
      expect(Object.keys(r).sort()).toEqual(graph.nodes.map((n) => n.id).sort());
      for (const [id, e] of Object.entries(expected)) {
        expect(r[id].state, id).toBe(e.state);
        if (e.score === null) expect(r[id].score, id).toBeNull();
        else expect(r[id].score!, id).toBeCloseTo(e.score, 9);
      }
      for (const [id, ids] of Object.entries(sinking)) expect(sinkingSources(graph, r, id), id).toEqual(ids);
    });
  }
});

describe("reject fixtures", () => {
  test("required cases present", () => {
    for (const n of ["pin_value_bool", "unknown_op", "bad_by", "verdict_casing", "status_casing"]) {
      expect(rejectFiles).toContain(`${n}.json`);
    }
  });
  for (const f of rejectFiles) {
    test(f, () => {
      const { graph, reject } = JSON.parse(readFileSync(join(fixDir, "reject", f), "utf8"));
      expect(reject).toBe(true);
      let thrown: unknown;
      try {
        computeStability(graph);
      } catch (err) {
        thrown = err;
      }
      expect(isContractError(thrown), String(thrown)).toBe(true);
      expect(() => applyOverrides(graph)).toThrow();
    });
  }
});

test("prototype-named ids are ordinary keys", () => {
  const { graph } = load("prototype_ids.json");
  const r = computeStability(graph);
  expect(Object.hasOwn(r, "__proto__")).toBe(true);
  expect(r["__proto__"]).toEqual({ score: 0.5, state: "wobbling" });
  expect(applyOverrides(graph).pins["hasOwnProperty"]).toBe(0.3);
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
    expect(() => applyOverrides(bad(true))).toThrow(GraphError); // schema: bools are not numbers
    expect(() => applyOverrides(bad(NaN))).toThrow(/override 0/);
    expect(() => applyOverrides(bad(1.5))).toThrow(OverrideError);
    expect(() => applyOverrides(bad(0.5, "  "))).toThrow(OverrideError);
    expect(applyOverrides(bad(0.5)).pins[id]).toBe(0.5);
  });
  test("output-only fields are accepted and ignored", () => {
    const g = base();
    g.nodes[0].health = 0.1;
    g.stability = { [g.nodes[0].id]: 0.1 };
    expect(computeStability(g)).toEqual(computeStability(base()));
  });
  test("citation status required, forbidden elsewhere", () => {
    const g = base();
    delete g.nodes.find((n) => n.layer === "citation")!.status;
    expect(() => computeStability(g)).toThrow(GraphError);
    const h = base();
    h.nodes.find((n) => n.layer === "claim")!.status = "ok";
    expect(() => computeStability(h)).toThrow(GraphError);
  });
  test("applied view keeps only pins", () => {
    const g = base();
    expect((applyOverrides(g).graph.overrides ?? []).map((o) => o.op)).toEqual(["pin"]);
    expect((g.overrides ?? []).map((o) => o.op)).toEqual(["set_verdict", "pin"]);
  });
  for (const f of ["overrides.json", "pin_precedence.json"]) {
    test(`applied view rescores and reapplies identically: ${f}`, () => {
      const g = load(f).graph;
      const { graph: applied, pins } = applyOverrides(g);
      expect(computeStability(applied)).toEqual(computeStability(g));
      const again = applyOverrides(applied);
      expect(again.graph).toEqual(applied);
      expect(again.pins).toEqual(pins);
    });
  }
  test("applied view with structural ops can be scored again", () => {
    const g = withOps(
      { op: "delete_edge", by: "user", edge: ["ref3", "claimB"] },
      { op: "pin", by: "user", node: "ref3", value: 0.5, reason: "r" },
    );
    expect(computeStability(applyOverrides(g).graph)).toEqual(computeStability(g));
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
