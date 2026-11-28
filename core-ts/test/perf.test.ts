import { expect, test } from "vitest";
import { computeStability, pull, type Graph } from "../src/index";

function build(): Graph {
  const statuses = ["ok", "ok", "corrected", "concern", "ok", "retracted"] as const;
  const verdicts = ["supported", "partly", "supported", "cant_verify", "contradicted"] as const;
  const nodes: Graph["nodes"] = [];
  const edges: Graph["edges"] = [];
  for (let i = 0; i < 60; i++) nodes.push({ id: `r${i}`, layer: "citation", status: statuses[i % 6] });
  for (let i = 0; i < 120; i++) nodes.push({ id: `c${i}`, layer: "claim", kind: "cited" });
  for (let i = 0; i < 10; i++) nodes.push({ id: `k${i}`, layer: "conclusion" });
  for (let i = 0; i < 120; i++) {
    edges.push({ from: `r${i % 60}`, to: `c${i}`, role: "central", verdict: verdicts[i % 5] });
    edges.push({ from: `r${(i * 7 + 1) % 60}`, to: `c${i}`, role: i % 3 === 0 ? "central" : "context", verdict: verdicts[(i + 1) % 5] });
    edges.push({ from: `c${i}`, to: `k${i % 10}`, role: i % 4 === 0 ? "context" : "central" });
  }
  return { paper: { id: "perf" }, integrity: { status: "clean" }, nodes, edges, overrides: [], pulled: [] };
}

test("60-citation recompute under 50ms", () => {
  let g = build();
  expect(g.nodes.length).toBe(190);
  computeStability(g); // warm-up
  for (let i = 0; i < 10; i++) {
    const t0 = performance.now();
    g = pull(g, `r${i}`);
    const r = computeStability(g);
    const dt = performance.now() - t0;
    expect(r[`r${i}`].state).toBe("fallen");
    expect(dt).toBeLessThan(50);
  }
});
