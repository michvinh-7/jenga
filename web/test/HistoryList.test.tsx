import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test } from "vitest";
import HistoryList from "../components/HistoryList";
import { loadHistory, recordPaper, updatePaper } from "../lib/history";

beforeEach(() => localStorage.clear());

test("empty state explains what will appear and links to checking a paper", async () => {
  render(<HistoryList />);
  expect(await screen.findByText("No papers checked yet")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Check a paper" })).toHaveAttribute("href", "/#check");
});

test("lists checked papers newest first with status, summary and an Open link", async () => {
  recordPaper({ id: "p_old", title: "Old one", source: "doi", createdAt: Date.now() - 5000, status: "done", summary: "4 sources · 1 retracted", atRisk: 1, conclusions: 3 });
  recordPaper({ id: "p_new", title: "paper.pdf", source: "pdf", createdAt: Date.now(), status: "running" });
  render(<HistoryList />);
  const items = await screen.findAllByRole("listitem");
  expect(items.map((i) => i.getAttribute("data-id"))).toEqual(["p_new", "p_old"]);
  expect(within(items[0]).getByText("Checking")).toBeInTheDocument();
  expect(within(items[1]).getByText("Done")).toBeInTheDocument();
  expect(within(items[1]).getByText("4 sources · 1 retracted")).toBeInTheDocument();
  expect(within(items[1]).getByText("1 of 3 conclusions at risk")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Open Old one" })).toHaveAttribute("href", "/p/p_old");
});

test("titles are shown as plain text, never as markup", async () => {
  recordPaper({ id: "p_x", title: "<img src=x onerror=alert(1)> **bold**", source: "text", createdAt: Date.now(), status: "done" });
  const { container } = render(<HistoryList />);
  expect(await screen.findByText("<img src=x onerror=alert(1)> **bold**")).toBeInTheDocument();
  expect(container.querySelector("img")).toBeNull();
});

test("an old entry says the server may have deleted it", async () => {
  recordPaper({ id: "p_o", title: "Ancient", source: "text", createdAt: Date.now() - 9 * 86400000, status: "done" });
  render(<HistoryList />);
  expect(await screen.findByText(/may have deleted it/)).toBeInTheDocument();
});

test("remove drops one entry; clear asks first, then drops all", async () => {
  const user = userEvent.setup();
  recordPaper({ id: "a", title: "A", source: "text", createdAt: 2, status: "done" });
  recordPaper({ id: "b", title: "B", source: "text", createdAt: 1, status: "done" });
  render(<HistoryList />);
  await user.click(await screen.findByRole("button", { name: "Remove A from history" }));
  expect(loadHistory().map((e) => e.id)).toEqual(["b"]);
  await user.click(screen.getByRole("button", { name: "Clear history" }));
  expect(loadHistory()).toHaveLength(1); // not yet: it asks first
  await user.click(screen.getByRole("button", { name: "Yes, clear" }));
  expect(loadHistory()).toEqual([]);
  expect(await screen.findByText("No papers checked yet")).toBeInTheDocument();
});

test("the list follows changes made while it is open", async () => {
  recordPaper({ id: "a", title: "Live one", source: "text", createdAt: Date.now(), status: "running" });
  render(<HistoryList />);
  expect(await screen.findByText("Checking")).toBeInTheDocument();
  act(() => updatePaper("a", { status: "done", summary: "2 sources" }));
  expect(await screen.findByText("Done")).toBeInTheDocument();
  expect(screen.getByText("2 sources")).toBeInTheDocument();
});

test("a check left running for over an hour shows as unfinished", async () => {
  recordPaper({ id: "p_u", title: "Left open", source: "pdf", createdAt: Date.now() - 2 * 3600_000, status: "running" });
  render(<HistoryList />);
  expect(await screen.findByText("Unfinished")).toBeInTheDocument();
  expect(screen.queryByText("Checking")).toBeNull();
});
