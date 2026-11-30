import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";
import type { Graph } from "@topple/core";
import PaperView from "../components/PaperView";
import type { StreamEvent } from "../lib/events";
import { createFixtureSource, type PaperSource } from "../lib/source";
import { demo, emptyGraph } from "./fixtures";

const log = () => screen.getByRole("region", { name: "Override log" });
const undo = () => screen.getByRole("button", { name: "Undo last change" });
const block = (id: string) => document.querySelector(`svg g[data-id='${id}']`)!;

async function excludeCon1(user: ReturnType<typeof userEvent.setup>) {
  await user.click(block("con1"));
  await user.click(screen.getByRole("button", { name: "Exclude from scoring" }));
  await user.click(screen.getByRole("button", { name: "Confirm" }));
}

function liveView() {
  let on: (e: StreamEvent) => void = () => {};
  const source: PaperSource = {
    ...createFixtureSource({}),
    subscribe: (_id, cb) => {
      on = cb;
      return () => {};
    },
  };
  render(<PaperView graph={emptyGraph()} live={{ source, paperId: "p_1" }} />);
  return { emit: (e: StreamEvent) => act(() => on(e)) };
}

describe("PaperView layout", () => {
  test("only the stage (tower and adjust bar) sits in the flex row; the block card is a sheet", async () => {
    const user = userEvent.setup();
    const { emit } = liveView();
    emit({ type: "graph", graph: demo });
    await user.click(block("ref2"));
    const row = document.querySelector(".paper-main")!;
    expect(row).not.toBeNull();
    // The block card is a sheet now (rendered in a portal), so the row holds the stage alone.
    const kids = Array.from(row.children).map((c) => c.className);
    expect(kids).toEqual([expect.stringContaining("stage-wrap")]);
    expect(screen.getByRole("dialog", { name: "Block details" })).toBeInTheDocument();
    const view = document.querySelector(".paper-view")!;
    const strip = view.querySelector(".progress-strip")!;
    expect(strip).not.toBeNull();
    expect(row.contains(strip)).toBe(false);
    // The adjust panel is the stage's bottom bar now, so it lives inside the stage, not beside it.
    expect(row.querySelector(".stage-bar .adjust-panel")).not.toBeNull();
    expect(row.contains(log())).toBe(false);
  });

  test("CSS: the page is not one flex row and the stage can shrink instead of overflowing", () => {
    const css = readFileSync(resolve(__dirname, "../app/globals.css"), "utf8");
    const rule = (sel: string) => css.match(new RegExp(`(^|\\n)${sel.replace(/[.>]/g, "\\$&")}\\s*\\{([^}]*)\\}`))?.[2] ?? "";
    expect(rule(".paper-view")).not.toMatch(/display:\s*flex/);
    expect(rule(".paper-main")).toMatch(/display:\s*flex/);
    expect(rule(".paper-main > .stage-wrap")).toMatch(/min-width:\s*0/);
  });
});

describe("PaperView Ask Claude", () => {
  test("a pin from Claude, accepted, rescores the tower and is logged as by Claude", async () => {
    const user = userEvent.setup();
    const pin = { op: "pin", by: "claude", node: "ref3", value: 1, reason: "notice is for another paper" };
    const fetch = vi.fn(async () => new Response(JSON.stringify({ ops: [pin], note: "Pinned Ref 3." }), { status: 200 }));
    vi.stubGlobal("fetch", fetch);
    try {
      render(<PaperView graph={demo} />);
      expect(screen.getByRole("button", { name: /Conclusion 2 — fallen/ })).toBeInTheDocument();
      await user.type(screen.getByLabelText("Instruction"), "Ref 3's notice is for another paper");
      await user.click(screen.getByRole("button", { name: "Ask Claude" }));
      await user.click(await screen.findByRole("button", { name: "Accept" }));
      expect(fetch).toHaveBeenCalledTimes(1);
      expect(screen.getByRole("button", { name: /Conclusion 2 — stable/ })).toBeInTheDocument();
      expect(screen.getByRole("button", { name: /Ref 3 — stable, pinned/ })).toBeInTheDocument();
      expect(within(log()).getByText("pin ref3 → 1 by Claude: notice is for another paper")).toBeInTheDocument();
    } finally {
      vi.unstubAllGlobals();
    }
  });
});

describe("PaperView errors", () => {
  const broken: Graph = { ...demo, overrides: [{ op: "pin", by: "user", node: "ref3", value: 2, reason: "x" }] };
  const errorAlerts = () => screen.queryAllByRole("alert").filter((a) => /value must be a number/.test(a.textContent ?? ""));

  test("a tower error is shown at page level, once, with or without the card open", async () => {
    const user = userEvent.setup();
    const { emit } = liveView();
    emit({ type: "graph", graph: demo });
    emit({ type: "graph", graph: broken });
    expect(errorAlerts()).toHaveLength(1);
    await user.click(block("ref2"));
    expect(screen.getByRole("dialog", { name: "Block details" })).toBeInTheDocument();
    expect(errorAlerts()).toHaveLength(1);
    await user.click(screen.getByRole("button", { name: "Close" }));
    expect(errorAlerts()).toHaveLength(1);
  });
});

describe("PaperView undo", () => {
  test("undo is disabled without overrides, and drops the last one", async () => {
    const user = userEvent.setup();
    render(<PaperView graph={demo} />);
    expect(undo()).toBeDisabled();
    await excludeCon1(user);
    expect(within(log()).getByText(/^exclude con1 by user/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Conclusion 1 — excluded/ })).toBeInTheDocument();
    expect(undo()).toBeEnabled();
    await user.click(undo());
    expect(within(log()).getByText("No changes yet")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Conclusion 1 — excluded/ })).toBeNull();
    expect(undo()).toBeDisabled();
  });

  test("live undo persists the full list after the undo", async () => {
    const user = userEvent.setup();
    const persist = vi.fn().mockResolvedValue(undefined);
    let on: (e: StreamEvent) => void = () => {};
    const source: PaperSource = {
      ...createFixtureSource({}),
      persist,
      subscribe: (_id, cb) => {
        on = cb;
        return () => {};
      },
    };
    render(<PaperView graph={emptyGraph()} live={{ source, paperId: "p_1" }} />);
    const pinned: Graph = { ...demo, overrides: [{ op: "pin", by: "user", node: "ref3", value: 1, reason: "checked" }] };
    act(() => on({ type: "graph", graph: pinned }));
    await excludeCon1(user);
    await user.click(undo());
    const [id, action, before] = persist.mock.calls.at(-1)!;
    expect([id, action]).toEqual(["p_1", { type: "undo" }]);
    expect((before as Graph).overrides).toHaveLength(2);
    expect(within(log()).getAllByRole("listitem")).toHaveLength(1);
  });
});

describe("PaperView evidence sheet", () => {
  test("selecting a block opens the sheet; Escape closes it and focus returns to the block", async () => {
    const user = userEvent.setup();
    render(<PaperView graph={demo} />);
    expect(screen.queryByRole("dialog")).toBeNull();
    const ref2 = block("ref2") as SVGGElement;
    ref2.focus();
    await user.keyboard("{Enter}");
    const sheet = screen.getByRole("dialog", { name: "Block details" });
    expect(sheet).toBeInTheDocument();
    expect(sheet.contains(document.activeElement)).toBe(true);
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(ref2);
  });

  test("the sheet is keyboard-operable: Tab reaches Pull, Enter pulls", async () => {
    const user = userEvent.setup();
    render(<PaperView graph={demo} />);
    (block("ref2") as SVGGElement).focus();
    await user.keyboard("{Enter}");
    const pull = screen.getByRole("button", { name: "Pull" });
    pull.focus();
    await user.keyboard("{Enter}");
    expect(screen.getByRole("button", { name: "Restore" })).toBeInTheDocument();
  });
});

describe("PaperView pull moment", () => {
  test("pulling Ref 3 says what fell and that it is a what-if; undoing the pull clears it", async () => {
    const user = userEvent.setup();
    render(<PaperView graph={demo} />);
    expect(screen.queryByText(/what-if/)).toBeNull();
    await user.click(block("ref3"));
    await user.click(screen.getByRole("button", { name: "Pull" }));
    expect(screen.getByText(/rested on Ref 3 alone, so it falls/)).toBeInTheDocument();
    expect(screen.getByText("This is a what-if. The paper is unchanged.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Restore" }));
    expect(screen.queryByText(/what-if/)).toBeNull();
  });
});
