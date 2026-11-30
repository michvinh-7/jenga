import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";
import type { Graph } from "@topple/core";
import BlockCard from "../components/BlockCard";
import Tower from "../components/Tower";
import OverrideMenu from "../components/OverrideMenu";
import { initTower, type TowerState } from "../lib/towerState";
import { demo } from "./fixtures";

function renderMenu(id: string, graph: Graph = demo) {
  const onApply = vi.fn();
  render(<OverrideMenu state={initTower(graph)} id={id} onApply={onApply} />);
  return onApply;
}

function renderCard(id: string, state: TowerState = initTower(demo)) {
  const onApply = vi.fn();
  render(
    <BlockCard state={state} id={id} sinking={[]} onPull={() => {}} onRestore={() => {}} onClose={() => {}} onApply={onApply} />,
  );
  return onApply;
}

describe("OverrideMenu", () => {
  test("pin needs a reason and a value in range", async () => {
    const user = userEvent.setup();
    renderMenu("ref3");
    await user.click(screen.getByText("Pin a score"));
    const submit = screen.getByRole("button", { name: "Pin" });
    expect(submit).toBeDisabled();
    await user.type(screen.getByLabelText("Score"), "1.5");
    await user.type(screen.getByLabelText("Reason"), "wrong paper");
    expect(submit).toBeDisabled();
    expect(screen.getByText(/between 0 and 1/)).toBeInTheDocument();
  });

  test("pin with no reason shows why", async () => {
    const user = userEvent.setup();
    const onApply = renderMenu("ref3");
    await user.click(screen.getByText("Pin a score"));
    await user.type(screen.getByLabelText("Score"), "0.5");
    expect(screen.getByRole("button", { name: "Pin" })).toBeDisabled();
    expect(screen.getByText("A reason is required")).toBeInTheDocument();
    await user.type(screen.getByLabelText("Reason"), "   ");
    expect(screen.getByRole("button", { name: "Pin" })).toBeDisabled();
    expect(onApply).not.toHaveBeenCalled();
  });

  test("valid pin applies a user op", async () => {
    const user = userEvent.setup();
    const onApply = renderMenu("ref3");
    await user.click(screen.getByText("Pin a score"));
    await user.type(screen.getByLabelText("Score"), "1");
    await user.type(screen.getByLabelText("Reason"), "notice is for another paper");
    await user.click(screen.getByRole("button", { name: "Pin" }));
    expect(onApply).toHaveBeenCalledWith([
      { op: "pin", by: "user", node: "ref3", value: 1, reason: "notice is for another paper" },
    ]);
  });

  test("reclassify only offered on claims", () => {
    renderMenu("ref2");
    expect(screen.queryByText("Reclassify")).toBeNull();
  });

  test("reclassify on a claim hides the current kind", async () => {
    const user = userEvent.setup();
    const onApply = renderMenu("claimB");
    await user.click(screen.getByText("Reclassify"));
    expect(screen.queryByRole("button", { name: "Cited" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Own data" }));
    expect(onApply).toHaveBeenCalledWith([{ op: "reclassify", by: "user", node: "claimB", value: "own_data" }]);
  });

  test("exclude from scoring asks for confirmation", async () => {
    const user = userEvent.setup();
    const onApply = renderMenu("con1");
    await user.click(screen.getByRole("button", { name: "Exclude from scoring" }));
    expect(onApply).not.toHaveBeenCalled();
    expect(screen.getByText("Exclude from scoring?")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Confirm" }));
    expect(onApply).toHaveBeenCalledWith([{ op: "exclude", by: "user", node: "con1" }]);
    expect(screen.queryByText("Exclude from scoring?")).toBeNull();
  });

  test("cancelling exclude applies nothing", async () => {
    const user = userEvent.setup();
    const onApply = renderMenu("con1");
    await user.click(screen.getByRole("button", { name: "Exclude from scoring" }));
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onApply).not.toHaveBeenCalled();
    expect(screen.queryByText("Exclude from scoring?")).toBeNull();
    expect(screen.queryByRole("button", { name: "Confirm" })).toBeNull();
  });

  test("add link from a citation to a claim needs a verdict", async () => {
    const user = userEvent.setup();
    const onApply = renderMenu("ref2");
    await user.click(screen.getByText("Add link"));
    // claimB is already linked from ref2, so only claimC is offered
    const partner = screen.getByLabelText("Link to");
    expect(within(partner).queryByRole("option", { name: "Claim B" })).toBeNull();
    await user.selectOptions(partner, "claimC");
    expect(screen.getByRole("button", { name: "Add" })).toBeDisabled();
    await user.selectOptions(screen.getByLabelText("Role"), "context");
    await user.selectOptions(screen.getByLabelText("Verdict"), "partly");
    await user.click(screen.getByRole("button", { name: "Add" }));
    expect(onApply).toHaveBeenCalledWith([
      { op: "add_edge", by: "user", edge: ["ref2", "claimC"], role: "context", verdict: "partly" },
    ]);
  });

  test("add link from a claim up to a conclusion has no verdict", async () => {
    const user = userEvent.setup();
    const onApply = renderMenu("claimB");
    await user.click(screen.getByText("Add link"));
    expect(screen.queryByLabelText("Verdict")).toBeNull();
    await user.selectOptions(screen.getByLabelText("Link to"), "con2");
    await user.click(screen.getByRole("button", { name: "Add" }));
    expect(onApply).toHaveBeenCalledWith([{ op: "add_edge", by: "user", edge: ["claimB", "con2"], role: "central" }]);
  });
});

describe("BlockCard overrides", () => {
  test("change verdict on an edge", async () => {
    const user = userEvent.setup();
    const onApply = renderCard("claimB");
    const row = document.querySelector('[data-edge="ref2->claimB"]') as HTMLElement;
    await user.click(within(row).getByRole("button", { name: "Change verdict" }));
    await user.click(within(row).getByRole("button", { name: "Partly" }));
    expect(onApply).toHaveBeenCalledWith([
      { op: "set_verdict", by: "user", edge: ["ref2", "claimB"], verdict: "partly" },
    ]);
  });

  test("role flip and delete link on an edge; no verdict control on claim to conclusion", async () => {
    const user = userEvent.setup();
    const onApply = renderCard("claimB");
    const row = document.querySelector('[data-edge="ref3->claimB"]') as HTMLElement;
    await user.click(within(row).getByRole("button", { name: "Make central" }));
    expect(onApply).toHaveBeenLastCalledWith([{ op: "set_role", by: "user", edge: ["ref3", "claimB"], role: "central" }]);
    await user.click(within(row).getByRole("button", { name: "Delete link" }));
    expect(onApply).toHaveBeenLastCalledWith([{ op: "delete_edge", by: "user", edge: ["ref3", "claimB"] }]);
  });

  test("conclusion edge rows offer no verdict change", () => {
    renderCard("con1");
    expect(screen.queryByRole("button", { name: "Change verdict" })).toBeNull();
  });

  test("core error is shown, not swallowed", () => {
    const state = { ...initTower(demo), error: "op 0 (pin): value must be between 0 and 1" };
    renderCard("ref3", state);
    expect(screen.getByRole("alert")).toHaveTextContent("value must be between 0 and 1");
  });

  test("card lists only this block's changes, and a pinned block is marked", () => {
    const graph: Graph = {
      ...demo,
      overrides: [
        { op: "pin", by: "user", node: "ref3", value: 1, reason: "other paper" },
        { op: "exclude", by: "user", node: "con1", reason: "x" },
      ],
    };
    const state = initTower(graph);
    renderCard("ref3", state);
    expect(screen.getByText(/pin ref3 → 1 by user: other paper/)).toBeInTheDocument();
    expect(screen.queryByText(/exclude con1/)).toBeNull();
  });

  test("a selected id missing from the graph renders nothing", () => {
    renderCard("nope");
    expect(screen.queryByRole("complementary")).toBeNull();
  });

  test("pinned block shows a pin marker in the tower", () => {
    const graph: Graph = { ...demo, overrides: [{ op: "pin", by: "user", node: "ref3", value: 1, reason: "other paper" }] };
    render(<Tower state={initTower(graph)} selected={null} onSelect={() => {}} onPull={() => {}} />);
    expect(screen.getByRole("button", { name: /Ref 3 — .*, pinned/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Ref 2 — [a-z]+$/ })).toBeInTheDocument();
  });

  test("verdict wording for edges with no quote", () => {
    renderCard("claimB");
    expect(screen.getAllByText("No quote recorded").length).toBeGreaterThan(0);
  });

  test("override forms reset when the selected block changes", async () => {
    const user = userEvent.setup();
    const state = initTower(demo);
    const card = (id: string) => (
      <BlockCard state={state} id={id} sinking={[]} onPull={() => {}} onRestore={() => {}} onClose={() => {}} onApply={() => {}} />
    );
    const { rerender } = render(card("ref3"));
    await user.click(screen.getByText("Pin a score"));
    await user.type(screen.getByLabelText("Score"), "0.5");
    await user.type(screen.getByLabelText("Reason"), "meant for ref3");
    rerender(card("ref2"));
    expect(screen.queryByLabelText("Reason")).toBeNull();
    await user.click(screen.getByText("Pin a score"));
    expect(screen.getByLabelText("Reason")).toHaveValue("");
    expect(screen.getByLabelText("Score")).toHaveValue(null);

    await user.click(screen.getByText("Add link"));
    await user.selectOptions(screen.getByLabelText("Link to"), "claimC");
    rerender(card("ref3"));
    expect(screen.queryByLabelText("Link to")).toBeNull();
  });
});
