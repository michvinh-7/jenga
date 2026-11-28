import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";
import type { Graph } from "@jenga/core";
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
