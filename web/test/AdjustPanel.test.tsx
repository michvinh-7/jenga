import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";
import AdjustPanel from "../components/AdjustPanel";
import { initTower } from "../lib/towerState";
import { demo } from "./fixtures";

const state = initTower(demo);
const pin = { op: "pin", by: "claude", node: "ref3", value: 0.1, reason: "weak" };
const reply = (status: number, body: unknown) =>
  vi.fn(async (_u: unknown, _i?: unknown) => new Response(JSON.stringify(body), { status }));

function setup(f: ReturnType<typeof reply>) {
  const onAccept = vi.fn();
  const onPreview = vi.fn();
  render(<AdjustPanel state={state} paperId="mock" onAccept={onAccept} onPreview={onPreview} fetch={f as any} />);
  return { onAccept, onPreview };
}
async function ask(text = "make ref3 weak") {
  await userEvent.type(screen.getByLabelText("Instruction"), text);
  await userEvent.click(screen.getByRole("button", { name: "Ask Claude" }));
}

describe("AdjustPanel", () => {
  test("button disabled while empty; counter updates", async () => {
    setup(reply(200, {}));
    expect(screen.getByRole("button", { name: "Ask Claude" })).toBeDisabled();
    expect(screen.getByText("0 / 1000")).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Instruction"), "abc");
    expect(screen.getByText("3 / 1000")).toBeInTheDocument();
  });

  test("previews then applies only on Accept", async () => {
    const f = reply(200, { ops: [pin], note: "Pinned it." });
    const { onAccept, onPreview } = setup(f);
    await ask();
    expect(await screen.findByText("Pinned it.")).toBeInTheDocument();
    expect(screen.getByText(/pin ref3 → 0.1 by Claude: weak/)).toBeInTheDocument();
    expect(onPreview).toHaveBeenCalledTimes(1);
    expect(onPreview.mock.calls[0][0]).toContain("ref3");
    expect(onAccept).not.toHaveBeenCalled();
    const body = JSON.parse((f.mock.calls[0][1] as RequestInit).body as string);
    expect(body).toMatchObject({ paperId: "mock", instruction: "make ref3 weak" });
    await userEvent.click(screen.getByRole("button", { name: "Accept" }));
    expect(onAccept).toHaveBeenCalledWith([pin]);
    expect(onPreview).toHaveBeenLastCalledWith(null);
    expect(screen.queryByRole("button", { name: "Accept" })).not.toBeInTheDocument();
  });

  test("Reject clears the preview without applying", async () => {
    const { onAccept, onPreview } = setup(reply(200, { ops: [pin], note: "" }));
    await ask();
    await userEvent.click(await screen.findByRole("button", { name: "Reject" }));
    expect(onAccept).not.toHaveBeenCalled();
    expect(onPreview).toHaveBeenLastCalledWith(null);
    expect(screen.queryByRole("button", { name: "Accept" })).not.toBeInTheDocument();
  });

  test("422 shows an alert and changes nothing", async () => {
    const { onAccept, onPreview } = setup(reply(422, { error: "op 0 (exclude): node 'nope' does not exist" }));
    await ask();
    expect(await screen.findByRole("alert")).toHaveTextContent(/nope/);
    expect(onAccept).not.toHaveBeenCalled();
    expect(onPreview).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: "Accept" })).not.toBeInTheDocument();
  });

  test("network failure shows a readable alert", async () => {
    const f = vi.fn(async () => {
      throw new Error("offline");
    });
    setup(f as any);
    await ask();
    expect(await screen.findByRole("alert")).toHaveTextContent(/couldn't reach/i);
  });

  test("ops that fail preview are not offered", async () => {
    const { onPreview } = setup(reply(200, { ops: [{ op: "exclude", by: "claude", node: "nope" }], note: "" }));
    await ask();
    expect(await screen.findByRole("alert")).toHaveTextContent(/nope/);
    expect(screen.queryByRole("button", { name: "Accept" })).not.toBeInTheDocument();
    expect(onPreview).not.toHaveBeenCalled();
  });

  test("note renders as literal text", async () => {
    setup(reply(200, { ops: [pin], note: "<img src=x onerror=alert(1)>" }));
    await ask();
    await waitFor(() => expect(screen.getByText("<img src=x onerror=alert(1)>")).toBeInTheDocument());
    expect(document.querySelector("img")).toBeNull();
  });
});
