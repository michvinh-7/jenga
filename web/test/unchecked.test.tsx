import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";
import { sinkingSources, type Graph } from "@topple/core";
import BlockCard from "../components/BlockCard";
import Legend from "../components/Legend";
import TallyPanel from "../components/TallyPanel";
import Tower from "../components/Tower";
import { tally, tallyCaption } from "../lib/tally";
import { initTower, useTower } from "../lib/towerState";
import { demo } from "./fixtures";

const withNode = (id: string, patch: object): Graph => ({
  ...demo,
  nodes: demo.nodes.map((n) => (n.id === id ? { ...n, ...patch } : n)),
});

/** ref2 was found, but nobody could ask whether it has been retracted. */
const noDoi = withNode("ref2", { status: "ok", doi: null, evidence: { notice_check: "unavailable" } });
const noAnswer = withNode("ref2", { status: "ok", doi: "10.1/x", evidence: { notice_check: "unavailable" } });

const counts = (g: Graph) => tally(g, initTower(g).results);

function card(id: string, graph: Graph) {
  const state = initTower(graph);
  render(
    <BlockCard state={state} id={id} sinking={sinkingSources(state.graph, state.results, id)}
      onPull={() => {}} onRestore={() => {}} onClose={() => {}} onApply={() => {}} />,
  );
}

function Harness({ graph }: { graph: Graph }) {
  const t = useTower(graph);
  return <Tower state={t} selected={null} onSelect={() => {}} onPull={() => {}} />;
}

const block = (id: string) => document.querySelector(`[data-id="${id}"]`)!;

describe("a source whose retraction check never ran", () => {
  test("is counted and named in the caption and the panel", () => {
    expect(counts(noDoi).unchecked).toBe(1);
    expect(tallyCaption(counts(noDoi))).toContain("1 not checked for retraction");
    render(<TallyPanel tally={counts(noDoi)} />);
    expect(screen.getByText("1 source not checked for retraction")).toBeInTheDocument();
  });

  test("changes no score and adds nothing to the tally of an ordinary paper", () => {
    expect(initTower(noDoi).results).toEqual(initTower(demo).results);
    expect(counts(demo).unchecked).toBe(0);
    expect(tallyCaption(counts(demo))).not.toContain("not checked");
  });

  test("a retraction already known is not reported as unchecked", () => {
    const g = withNode("ref2", { status: "retracted", evidence: { notice_check: "unavailable" } });
    expect(counts(g).unchecked).toBe(0);
  });

  test("is outlined and named on the tower, and other sources are not", () => {
    render(<Harness graph={noDoi} />);
    expect(block("ref2").getAttribute("aria-label")).toContain("not checked for retraction");
    expect(block("ref2").querySelector('[data-unchecked="true"]')).not.toBeNull();
    expect(document.querySelectorAll('[data-unchecked="true"]')).toHaveLength(1);
  });

  test("does not say stable on its card, and says there was no DOI to check", () => {
    card("ref2", noDoi);
    expect(screen.getByText("not checked")).toBeInTheDocument();
    expect(screen.queryByText("stable")).toBeNull();
    expect(screen.getByText(/no DOI/)).toBeInTheDocument();
  });

  test("with a DOI, says the check did not get an answer", () => {
    card("ref2", noAnswer);
    expect(screen.getByText(/did not get a complete answer/)).toBeInTheDocument();
    expect(screen.queryByText(/no DOI/)).toBeNull();
  });

  test("has a legend entry", () => {
    render(<Legend />);
    expect(screen.getByText("Dashed: retraction not checked")).toBeInTheDocument();
  });
});
