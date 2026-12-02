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
  sessionStorage.clear();
  localStorage.clear();
  push.mockReset();
});

test("searchLibrary sends the words, parses rows and drops malformed ones", async () => {
  const f = vi.fn().mockResolvedValue(reply([row(), { id: 5 }, row({ sources: -1 })]));
  const out = await searchLibrary("http://api/", " sleep memory ", { fetch: f });
  expect(f).toHaveBeenCalledWith("http://api/library?q=sleep%20memory&limit=50", { headers: {} });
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

// ---- owner access ----------------------------------------------------------------------------------------

import AdminTokenForm from "../components/AdminTokenForm";
import { adminTokenRemembered, clearAdminToken, loadAdminToken, saveAdminToken } from "../lib/admin";

test("the admin token is stored apart from the provider settings and only on request", () => {
  sessionStorage.clear();
  clearAdminToken();
  expect(loadAdminToken()).toBe("");
  saveAdminToken("  tok-1  ", false);
  expect(loadAdminToken()).toBe("tok-1");
  expect(adminTokenRemembered()).toBe(false);
  saveAdminToken("tok-2", true);
  expect(adminTokenRemembered()).toBe(true);
  expect(localStorage.getItem("topple.settings")).toBeNull();
  clearAdminToken();
  expect(loadAdminToken()).toBe("");
});

test("library calls carry the token only when there is one", async () => {
  const f = vi.fn().mockImplementation(async () => reply([row({ source: "pdf" })]));
  await searchLibrary("http://api", "", { fetch: f });
  expect(f.mock.calls[0][1].headers).toEqual({});
  const out = await searchLibrary("http://api", "", { fetch: f, adminToken: "tok" });
  expect(f.mock.calls[1][1].headers).toEqual({ "X-Topple-Admin": "tok" });
  expect(out[0].source).toBe("pdf");
  const g = vi.fn().mockResolvedValue(reply({ id: "p_new" }));
  await openLibraryPaper("http://api", "p_x", { fetch: g, adminToken: "tok" });
  expect(g.mock.calls[0][1]).toMatchObject({ method: "POST", headers: { "X-Topple-Admin": "tok" } });
});

test("with a saved token the list says owner view, labels each kind, and sends the token", async () => {
  saveAdminToken("tok", true);
  const f = vi.fn().mockResolvedValue(reply([row({ source: "pdf", title: "My manuscript" }), row({ id: "p_bbbbbbbbbbbb", source: "doi", title: "Public" })]));
  render(<LibrarySearch apiUrl="http://api" fetchFn={f} />);
  expect(await screen.findByText("My manuscript")).toBeInTheDocument();
  expect(screen.getByText(/Owner view/)).toBeInTheDocument();
  expect(screen.getByText("PDF")).toBeInTheDocument();
  expect(f.mock.calls[0][1].headers).toEqual({ "X-Topple-Admin": "tok" });
  clearAdminToken();
});

test("a wrong token says so and points at Settings", async () => {
  saveAdminToken("bad", true);
  const f = vi.fn().mockResolvedValue(reply({ detail: "That admin token isn't right" }, 403));
  render(<LibrarySearch apiUrl="http://api" fetchFn={f} />);
  expect(await screen.findByRole("alert")).toHaveTextContent("Check or remove it in Settings");
  clearAdminToken();
});

test("opening an uploaded paper remembers it with its real kind", async () => {
  saveAdminToken("tok", true);
  const f = vi.fn().mockImplementation(async (_u: string, init?: RequestInit) =>
    init?.method === "POST" ? reply({ id: "p_copy00000000" }) : reply([row({ source: "pdf" })]));
  render(<LibrarySearch apiUrl="http://api" fetchFn={f} />);
  await userEvent.click(await screen.findByRole("button", { name: "Open Sleep and memory" }));
  await waitFor(() => expect(push).toHaveBeenCalled());
  expect(loadHistory()[0]).toMatchObject({ id: "p_copy00000000", source: "pdf" });
  clearAdminToken();
});

test("the owner form saves, replaces and removes the token", async () => {
  clearAdminToken();
  render(<AdminTokenForm />);
  await userEvent.click(screen.getByRole("button", { name: "Save token" }));
  expect(screen.getByText("Paste the token first.")).toBeInTheDocument();
  await userEvent.type(screen.getByLabelText("Admin token"), "secret-123");
  await userEvent.click(screen.getByRole("button", { name: "Save token" }));
  expect(loadAdminToken()).toBe("secret-123");
  expect(await screen.findByText(/saved on this device/i)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Remove token" }));
  expect(loadAdminToken()).toBe("");
});
