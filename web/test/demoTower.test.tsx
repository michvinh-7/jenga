import { expect, test } from "vitest";
import { render, screen } from "@testing-library/react";
import { applyOverrides, computeStability, type Graph } from "@topple/core";
import Home from "../app/page";
import demoJson from "../public/papers/demo.json";

const graph = demoJson as unknown as Graph;
const node = (id: string) => graph.nodes.find((n) => n.id === id)!;

test("the shipped tower is the real lung cancer run, with no manual changes", () => {
  expect(graph.paper).toMatchObject({ id: "demo", demo: true });
  expect(String(graph.paper.title)).toMatch(/^Leveraging circulating microbiome signatures/);
  expect(graph.overrides).toEqual([]);
  expect(graph.pulled).toEqual([]);
  expect(node("cit_19").status).toBe("retracted");
});

test("scores computed in the browser match the stored run, and the first conclusion falls", () => {
  const results = computeStability(applyOverrides(graph).graph);
  for (const n of graph.nodes) expect(results[n.id]?.score ?? null).toBe(graph.stability![n.id] ?? null);
  expect(results.con_1.state).toBe("fallen");
  expect(results.con_2.state).not.toBe("fallen");
  expect(results.con_3.state).not.toBe("fallen");
});

test("the caption credits the paper, links to it and says how it was checked", async () => {
  render(await Home());
  expect(screen.queryByText(/Sample data/)).toBeNull();
  expect(screen.getByRole("link", { name: String(graph.paper.title) })).toHaveAttribute(
    "href",
    "https://doi.org/10.1186/s12967-023-04582-w",
  );
  const caption = screen.getByText(/Real Topple run/).textContent!;
  expect(caption).toContain("Zhou et al., J Transl Med 2023, CC BY 4.0");
  expect(caption).toContain("retracted after this paper was published");
  expect(caption).toContain("Checked 3 Dec 2026 with Claude Sonnet 5.5, mostly from abstracts");
});
