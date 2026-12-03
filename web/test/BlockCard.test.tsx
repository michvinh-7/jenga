import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";
import { sinkingSources, type Graph } from "@topple/core";
import BlockCard from "../components/BlockCard";
import { initTower, towerReducer } from "../lib/towerState";
import { demo } from "./fixtures";

function renderCard(id: string, graph: Graph = demo) {
  const state = initTower(graph);
  const dispatch = vi.fn();
  const onClose = vi.fn();
  render(
    <BlockCard
      state={state}
      id={id}
      sinking={sinkingSources(state.graph, state.results, id)}
      onPull={(i) => dispatch({ type: "pull", id: i })}
      onRestore={(i) => dispatch({ type: "restore", id: i })}
      onClose={onClose}
      onApply={() => {}}
    />,
  );
  return { dispatch, onClose };
}

const withNode = (id: string, patch: object): Graph => ({
  ...demo,
  nodes: demo.nodes.map((n) => (n.id === id ? { ...n, ...patch } : n)),
});

describe("BlockCard", () => {
  test("fallen conclusion shows what sank it", () => {
    renderCard("con2");
    expect(screen.getByText(/What sank it/)).toBeInTheDocument();
    expect(screen.getAllByText(/Ref 3/).length).toBeGreaterThan(0);
  });

  test("retracted citation links its notice", () => {
    renderCard("ref3", withNode("ref3", { evidence: { notice_url: "https://example.org/notice" } }));
    const link = screen.getByRole("link", { name: /notice/i });
    expect(link).toHaveAttribute("href", "https://example.org/notice");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(link).toHaveAttribute("target", "_blank");
  });

  test("non-http notice url is text, not a link", () => {
    renderCard("ref3", withNode("ref3", { evidence: { notice_url: "javascript:alert(1)" } }));
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.getByText(/javascript:alert\(1\)/)).toBeInTheDocument();
  });

  test("a source that could not be looked up says why and shows the printed reference", () => {
    renderCard("ref3", withNode("ref3", {
      status: "unresolved",
      evidence: { lookup_reason: "No record matches the title", reference: "Furst DE. <b>Lupus</b>. 1996." },
    }));
    expect(screen.getByText("No record matches the title")).toBeInTheDocument();
    expect(screen.getByText("Furst DE. <b>Lupus</b>. 1996.")).toBeInTheDocument();
  });

  test("an older source with no lookup notes shows no empty sections", () => {
    renderCard("ref3", withNode("ref3", { status: "unresolved", evidence: null }));
    expect(screen.queryByText(/Why it wasn't recognised/)).toBeNull();
    expect(screen.queryByText(/Reference as printed/)).toBeNull();
  });

  test("pull then restore", async () => {
    const user = userEvent.setup();
    const { dispatch } = renderCard("ref2");
    await user.click(screen.getByRole("button", { name: "Pull" }));
    expect(dispatch).toHaveBeenCalledWith({ type: "pull", id: "ref2" });
  });

  test("restore shown for pulled blocks", async () => {
    const user = userEvent.setup();
    const pulled = towerReducer(initTower(demo), { type: "pull", id: "ref2" }).graph;
    const { dispatch } = renderCard("ref2", pulled);
    expect(screen.queryByRole("button", { name: "Pull" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Restore" }));
    expect(dispatch).toHaveBeenCalledWith({ type: "restore", id: "ref2" });
  });

  test("paper text is shown literally", () => {
    renderCard("claimC", withNode("claimC", { text: "<img src=x onerror=alert(1)> ## Heading" }));
    expect(screen.getAllByText("<img src=x onerror=alert(1)> ## Heading").length).toBeGreaterThan(0);
    expect(document.querySelector("img")).toBeNull();
  });

  test("no pull button on conclusions", () => {
    renderCard("con1");
    expect(screen.queryByRole("button", { name: "Pull" })).toBeNull();
  });

  test("edge quote shows in quotation marks with verdict words", () => {
    const g: Graph = {
      ...demo,
      edges: demo.edges.map((e) =>
        e.from === "ref2" && e.to === "claimB" ? { ...e, evidence: { quote: "it works" } } : e,
      ),
    };
    renderCard("claimB", g);
    expect(screen.getByText(/“it works”/)).toBeInTheDocument();
    expect(screen.getAllByText(/Supported/).length).toBeGreaterThan(0);
  });

  test("score has two decimals and state in words", () => {
    renderCard("ref2");
    expect(screen.getByText(/1\.00/)).toBeInTheDocument();
    expect(screen.getByText(/stable/i)).toBeInTheDocument();
  });

  test("close button calls onClose", async () => {
    const user = userEvent.setup();
    const { onClose } = renderCard("ref2");
    await user.click(screen.getByRole("button", { name: "Close" }));
    expect(onClose).toHaveBeenCalled();
  });

  test("a retracted source gets the red notice panel with a safe link", () => {
    renderCard("ref3", withNode("ref3", { status: "retracted", evidence: { notice_url: "https://example.org/notice" } }));
    const panel = screen.getByText("This source has been retracted.").closest("[role='note']")!;
    expect(panel.className).toMatch(/danger/);
    const link = within(panel as HTMLElement).getByRole("link", { name: /notice/i });
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(link).toHaveAttribute("target", "_blank");
  });

  test("an unchecked retraction lookup is not reported as 'No notices'", () => {
    renderCard("ref3", withNode("ref3", { status: "ok", evidence: { notice_check: "unavailable" } }));
    expect(screen.getByText("Retraction check unavailable")).toBeInTheDocument();
    expect(screen.queryByText("No notices")).toBeNull();
  });

  test("a can't-verify link explains why it is left out of the score", () => {
    const g: Graph = {
      ...demo,
      edges: demo.edges.map((e) => (e.from === "ref2" && e.to === "claimB" ? { ...e, verdict: "cant_verify" as const } : e)),
    };
    renderCard("claimB", g);
    expect(screen.getByText(/left out of the score/)).toBeInTheDocument();
  });

  test("the verdict is a badge with the source after it, and the quote sits in a quote block", () => {
    const g: Graph = {
      ...demo,
      edges: demo.edges.map((e) =>
        e.from === "ref2" && e.to === "claimB" ? { ...e, verdict: "supported" as const, evidence: { quote: "it works" } } : e,
      ),
    };
    renderCard("claimB", g);
    const row = document.querySelector("[data-edge='ref2->claimB']")!;
    expect(row.querySelector("blockquote")?.textContent).toBe("“it works”");
    expect(row.textContent!.indexOf("Supported")).toBeLessThan(row.textContent!.indexOf("Ref 2"));
  });
});
