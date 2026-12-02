import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test, vi } from "vitest";
import LibrarySearch from "../components/LibrarySearch";
import { loadHistory } from "../lib/history";
import { openLibraryPaper, searchLibrary } from "../lib/library";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

const row = (o: Record<string, unknown> = {}) => ({
  id: "p_aaaaaaaaaaaa", title: "Sleep and memory", doi: "10.1/a", created_at: "2026-12-01T10:00:00+00:00",
  model: "m", sources: 4, claims: 3, conclusions: 2, retracted: 1, ...o,
});
const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

beforeEach(() => {
  localStorage.clear();
  push.mockReset();
});

test("searchLibrary sends the words, parses rows and drops malformed ones", async () => {
  const f = vi.fn().mockResolvedValue(reply([row(), { id: 5 }, row({ sources: -1 })]));
  const out = await searchLibrary("http://api/", " sleep memory ", { fetch: f });
  expect(f).toHaveBeenCalledWith("http://api/library?q=sleep%20memory&limit=50");
  expect(out).toEqual([expect.objectContaining({ id: "p_aaaaaaaaaaaa", title: "Sleep and memory", doi: "10.1/a", retracted: 1 })]);
});

test("searchLibrary and openLibraryPaper surface the server's message", async () => {
  const f = vi.fn().mockResolvedValue(reply({ detail: "You've opened 30 papers this hour" }, 429));
  await expect(openLibraryPaper("http://api", "p_x", { fetch: f })).rejects.toMatchObject({ status: 429, message: "You've opened 30 papers this hour" });
  await expect(searchLibrary("http://api", "", { fetch: vi.fn().mockResolvedValue(reply({ nope: 1 })) })).rejects.toThrow(/couldn't read/);
});

test("lists papers, searches as you type, and ignores nothing but the stale answer", async () => {
  const f = vi.fn().mockImplementation(async (url: string) =>
    reply(url.includes("q=cof") ? [row({ id: "p_bbbbbbbbbbbb", title: "Coffee and focus", retracted: 0 })] : [row()]));
  render(<LibrarySearch apiUrl="http://api" fetchFn={f} />);
  expect(await screen.findByText("Sleep and memory")).toBeInTheDocument();
  expect(screen.getByText("1 retracted")).toBeInTheDocument();
  await userEvent.type(screen.getByRole("searchbox", { name: "Search by title or DOI" }), "cof");
  expect(await screen.findByText("Coffee and focus")).toBeInTheDocument();
  expect(screen.queryByText("Sleep and memory")).toBeNull();
});

test("says so when nothing matches", async () => {
  render(<LibrarySearch apiUrl="http://api" fetchFn={vi.fn().mockResolvedValue(reply([]))} />);
  expect(await screen.findByText("No papers have been checked yet.")).toBeInTheDocument();
  await userEvent.type(screen.getByRole("searchbox"), "zzz");
  expect(await screen.findByText("No checked paper matches that.")).toBeInTheDocument();
});

test("Open makes a copy, remembers it in History and goes to it", async () => {
  const f = vi.fn().mockImplementation(async (url: string, init?: RequestInit) =>
    init?.method === "POST" ? reply({ id: "p_copy00000000" }) : reply([row()]));
  render(<LibrarySearch apiUrl="http://api" fetchFn={f} />);
  await userEvent.click(await screen.findByRole("button", { name: "Open Sleep and memory" }));
  await waitFor(() => expect(push).toHaveBeenCalledWith("/p/p_copy00000000"));
  expect(loadHistory()[0]).toMatchObject({ id: "p_copy00000000", title: "Sleep and memory", source: "doi", status: "done" });
});

test("a failed open shows the reason and stays put", async () => {
  const f = vi.fn().mockImplementation(async (_u: string, init?: RequestInit) =>
    init?.method === "POST" ? reply({ detail: "Paper not found" }, 404) : reply([row()]));
  render(<LibrarySearch apiUrl="http://api" fetchFn={f} />);
  await userEvent.click(await screen.findByRole("button", { name: "Open Sleep and memory" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Paper not found");
  expect(push).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: "Open Sleep and memory" })).toBeEnabled();
});

test("titles are plain text, never markup", async () => {
  const f = vi.fn().mockResolvedValue(reply([row({ title: "<img src=x onerror=alert(1)>" })]));
  const { container } = render(<LibrarySearch apiUrl="http://api" fetchFn={f} />);
  expect(await screen.findByText("<img src=x onerror=alert(1)>")).toBeInTheDocument();
  expect(container.querySelector("img")).toBeNull();
});
