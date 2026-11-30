import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";
import type { Graph } from "@topple/core";
import Tower from "../components/Tower";
import Home from "../app/page";
import { SLIDE_DOWN } from "../lib/motion";
import { stateStyle } from "../lib/style";
import { initTower, useTower } from "../lib/towerState";
import { big, demo } from "./fixtures";

const SLATE = stateStyle("stable", "own_data", "dark").fill;
/** The block body's fill (the first rect inside the block that has a fill colour). */
const fill = (id: string) =>
  Array.from(document.querySelectorAll(`[data-id="${id}"] rect`))
    .map((r) => r.getAttribute("fill"))
    .find((f) => f && f !== "none" && !f.startsWith("url("));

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

  test("reclassify to own data turns the block slate and labels it", () => {
    const g: Graph = { ...demo, overrides: [{ op: "reclassify", by: "user", node: "claimB", value: "own_data" }] };
    render(<TowerHarness graph={g} />);
    expect(fill("claimB")).toBe(SLATE);
    expect(screen.getByText("Own data")).toBeTruthy();
  });

  test("reclassify away from own data drops the slate and the label", () => {
    const g: Graph = {
      ...demo,
      nodes: demo.nodes.map((n) => (n.id === "claimB" ? { ...n, kind: "own_data" } : n)),
      overrides: [{ op: "reclassify", by: "user", node: "claimB", value: "cited" }],
    };
    render(<TowerHarness graph={g} />);
    expect(fill("claimB")).not.toBe(SLATE);
    expect(screen.queryByText("Own data")).toBeNull();
  });

  test("a pulled citation's motion wrapper receives the downward slide", () => {
    render(<TowerHarness graph={{ ...demo, pulled: ["ref2"] }} />);
    const wrapper = (id: string) => document.querySelector(`[data-id="${id}"] > g`) as SVGGElement;
    expect(wrapper("ref2").getAttribute("data-slide")).toBe(String(SLIDE_DOWN));
    expect(wrapper("ref2").style.transform).toContain(`translateY(${SLIDE_DOWN}px)`);
    expect(wrapper("claimC").getAttribute("data-slide")).toBe("0");
  });

  test("pulling a citation by double-click slides it", () => {
    render(<TowerHarness graph={demo} />);
    const wrapper = () => document.querySelector('[data-id="ref2"] > g') as SVGGElement;
    expect(wrapper().getAttribute("data-slide")).toBe("0");
    fireEvent.doubleClick(screen.getByRole("button", { name: /Ref 2/ }));
    expect(wrapper().getAttribute("data-slide")).toBe(String(SLIDE_DOWN));
  });

  test("the overflow chip opens a list of hidden citations; choosing one selects it", async () => {
    const onSelect = vi.fn();
    render(<TowerHarness graph={big(60, 120, 10)} onSelect={onSelect} />);
    const chip = screen.getByRole("button", { name: "+36 more" });
    expect(chip).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("list", { name: "Hidden citations" })).toBeNull();
    await userEvent.click(chip);
    expect(chip).toHaveAttribute("aria-expanded", "true");
    const list = screen.getByRole("list", { name: "Hidden citations" });
    expect(within(list).getAllByRole("button")).toHaveLength(36);
    expect(within(list).queryByRole("button", { name: /^r5 —/ })).toBeNull(); // retracted stays in the tower
    await userEvent.click(within(list).getByRole("button", { name: "r0 — stable" }));
    expect(onSelect).toHaveBeenCalledWith("r0");
    expect(screen.queryByRole("list", { name: "Hidden citations" })).toBeNull();
  });

  test("the overflow chip works from the keyboard", () => {
    render(<TowerHarness graph={big(60, 120, 10)} />);
    const chip = screen.getByRole("button", { name: "+36 more" });
    fireEvent.keyDown(chip, { key: "Enter" });
    expect(chip).toHaveAttribute("aria-expanded", "true");
    fireEvent.keyDown(chip, { key: " " });
    expect(chip).toHaveAttribute("aria-expanded", "false");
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
  test("home page names the sample paper", async () => {
    render(await Home());
    // The "Demo paper" badge was replaced by the sample tab and the source caption on purpose.
    expect(screen.getByText("Sample tower (demo)")).toBeTruthy();
    // 6 blocks + the theme toggle + the "Ask Claude" and "Undo last change" buttons
    expect(screen.getAllByRole("button")).toHaveLength(9);
  });
});

describe("phone layout", () => {
  const stubMedia = (matches: boolean) =>
    vi.stubGlobal("matchMedia", (q: string) => ({
      matches,
      media: q,
      addEventListener: () => {},
      removeEventListener: () => {},
    }));

  test("below 640 px the tower is compact: 82 px blocks, no row labels", () => {
    stubMedia(true);
    const { container } = render(<TowerHarness graph={demo} />);
    expect(container.querySelector(".tower-frame")?.getAttribute("data-compact")).toBe("true");
    expect(container.querySelector(".tower-row-label")).toBeNull();
    const widths = Array.from(container.querySelectorAll("[data-id] rect")).map((r) => r.getAttribute("width"));
    expect(widths).toContain("82");
    vi.unstubAllGlobals();
  });

  test("on desktop (and on the server render) the tower keeps the full layout and its row labels", () => {
    stubMedia(false);
    const { container } = render(<TowerHarness graph={demo} />);
    expect(container.querySelector(".tower-frame")?.getAttribute("data-compact")).toBeNull();
    expect(container.querySelector(".tower-row-label")).not.toBeNull();
    vi.unstubAllGlobals();
  });
});
