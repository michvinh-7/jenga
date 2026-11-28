import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";
import type { Graph } from "@jenga/core";
import Tower from "../components/Tower";
import Home from "../app/page";
import { initTower, useTower } from "../lib/towerState";
import { demo } from "./fixtures";

function TowerHarness({
  graph,
  onSelect = () => {},
  onPull,
}: {
  graph: Graph;
  onSelect?: (id: string) => void;
  onPull?: (id: string) => void;
}) {
  const t = useTower(graph);
  return (
    <Tower
      state={t}
      selected={null}
      onSelect={onSelect}
      onPull={(id) => {
        onPull?.(id);
        t.dispatch({ type: "pull", id });
      }}
    />
  );
}

function dimmed(): string[] {
  return Array.from(document.querySelectorAll('[data-dimmed="true"]'))
    .map((e) => e.getAttribute("data-id")!)
    .sort();
}

const slab = () => document.querySelector('[data-testid="slab"]')!;

describe("Tower", () => {
  test("renders every block with its state", () => {
    render(<TowerHarness graph={demo} />);
    expect(screen.getByRole("button", { name: /Ref 3 — fallen/ })).toBeTruthy();
    expect(screen.getAllByRole("button")).toHaveLength(6);
  });

  test("click selects", () => {
    const onSelect = vi.fn();
    render(<TowerHarness graph={demo} onSelect={onSelect} />);
    fireEvent.click(screen.getByRole("button", { name: /Ref 2/ }));
    expect(onSelect).toHaveBeenCalledWith("ref2");
  });

  test("Enter and Space select", () => {
    const onSelect = vi.fn();
    render(<TowerHarness graph={demo} onSelect={onSelect} />);
    const b = screen.getByRole("button", { name: /Claim B/ });
    fireEvent.keyDown(b, { key: "Enter" });
    fireEvent.keyDown(b, { key: " " });
    expect(onSelect).toHaveBeenCalledTimes(2);
    expect(onSelect).toHaveBeenCalledWith("claimB");
  });

  test("hover lights the support path and leave clears it", () => {
    render(<TowerHarness graph={demo} />);
    const c = screen.getByRole("button", { name: /Claim C/ });
    fireEvent.mouseEnter(c);
    expect(dimmed()).toEqual(["claimB", "con1", "ref2"]);
    fireEvent.mouseLeave(c);
    expect(dimmed()).toEqual([]);
  });

  test("double-click pulls a citation but never a conclusion", () => {
    const onPull = vi.fn();
    render(<TowerHarness graph={demo} onPull={onPull} />);
    fireEvent.doubleClick(screen.getByRole("button", { name: /Conclusion 1/ }));
    expect(onPull).not.toHaveBeenCalled();
    fireEvent.doubleClick(screen.getByRole("button", { name: /Ref 3/ }));
    expect(onPull).toHaveBeenCalledWith("ref3");
  });

  test("highlighted blocks get a glow", () => {
    render(
      <Tower
        state={initTower(demo)}
        selected={null}
        highlight={["ref2"]}
        onSelect={() => {}}
        onPull={() => {}}
      />,
    );
    const marked = document.querySelectorAll('[data-highlight="true"]');
    expect(Array.from(marked).map((e) => e.getAttribute("data-id"))).toEqual(["ref2"]);
  });

  test("own-data claims are labelled", () => {
    const g: Graph = {
      ...demo,
      nodes: demo.nodes.map((n) => (n.id === "claimB" ? { ...n, kind: "own_data" } : n)),
    };
    render(<TowerHarness graph={g} />);
    expect(screen.getByText("Own data")).toBeTruthy();
  });

  test("clean integrity has no alert; hidden text shows one and a cracked slab", () => {
    const { unmount } = render(<TowerHarness graph={demo} />);
    expect(screen.queryByRole("alert")).toBeNull();
    expect(slab().getAttribute("data-cracked")).toBe("false");
    unmount();
    const g: Graph = { ...demo, integrity: { status: "hidden_text", hidden_text: ["a", "b"] } };
    render(<TowerHarness graph={g} />);
    expect(screen.getByRole("alert").textContent).toMatch(/Hidden text found in this document/);
    expect(slab().getAttribute("data-cracked")).toBe("true");
  });
});

describe("Home", () => {
  test("home page shows the demo badge", async () => {
    render(await Home());
    expect(screen.getByText("Demo paper")).toBeTruthy();
    expect(screen.getByText("Sample tower (demo)")).toBeTruthy();
    // 6 blocks + the "Ask Claude" button
    expect(screen.getAllByRole("button")).toHaveLength(7);
  });
});
