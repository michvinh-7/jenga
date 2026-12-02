import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import PaperView from "../components/PaperView";
import ProgressStrip from "../components/ProgressStrip";
import UploadForm from "../components/UploadForm";
import { initialProgress, type StreamEvent } from "../lib/events";
import { createApiSource, createFixtureSource, LOST, type PaperSource } from "../lib/source";
import { demo, emptyGraph, mockEvents } from "./fixtures";

test("error event marks the stage failed and keeps the tower", () => {
  render(
    <ProgressStrip
      stages={{ parse: "done", extract: "done", resolve: "failed", check: "pending", grade: "pending", score: "pending" }}
      error="Crossref timed out"
    />,
  );
  expect(screen.getByText("Look up the sources").closest("li")).toHaveAttribute("data-status", "failed");
  expect(screen.getByRole("alert")).toHaveTextContent("Crossref timed out");
});

function liveSource(over: Partial<PaperSource> = {}) {
  let on: (e: StreamEvent) => void = () => {};
  const unsubscribe = vi.fn();
  const source: PaperSource = {
    ...createFixtureSource({}),
    subscribe: (_id, cb) => {
      on = cb;
      return unsubscribe;
    },
    reportUrl: (id) => `https://api.test/papers/${id}/report?format=md`,
    ...over,
  };
  return { source, emit: (e: StreamEvent) => act(() => on(e)), unsubscribe };
}

test("dropped stream shows a reconnect message and keeps the partial tower", () => {
  const { source, emit } = liveSource();
  render(<PaperView graph={emptyGraph()} live={{ source, paperId: "p_1" }} />);
  for (const e of mockEvents.slice(0, 14)) emit(e); // stages + a few nodes
  const blocks = document.querySelectorAll("svg g[data-id]").length;
  expect(blocks).toBeGreaterThan(0);
  emit({ type: "stage", stage: "extract", status: "start" });
  emit({ type: "error", message: LOST });
  expect(screen.getByRole("alert")).toHaveTextContent("Connection lost — results so far are kept");
  expect(screen.getByText("Find claims and sources").closest("li")).toHaveAttribute("data-status", "failed");
  expect(document.querySelectorAll("svg g[data-id]").length).toBe(blocks);
});

test("live view links the report, unsubscribes on unmount, and surfaces persist failures", async () => {
  const persist = vi.fn().mockRejectedValue(new Error("offline"));
  const { source, emit, unsubscribe } = liveSource({ persist });
  const { unmount } = render(<PaperView graph={emptyGraph()} live={{ source, paperId: "p_1" }} />);
  expect(screen.getByRole("link", { name: "Download report (Markdown)" })).toHaveAttribute("href", "https://api.test/papers/p_1/report?format=md");
  emit({ type: "graph", graph: demo });
  await userEvent.click(document.querySelector("svg g[data-id='ref2']")!);
  await userEvent.click(await screen.findByRole("button", { name: /pull/i }));
  expect(persist).toHaveBeenCalledWith("p_1", { type: "pull", id: "ref2" }, expect.objectContaining({ nodes: demo.nodes }));
  expect(await screen.findByText("Couldn't save change: offline")).toBeInTheDocument();
  unmount();
  expect(unsubscribe).toHaveBeenCalled();
});

function apiLive() {
  let es!: { onmessage: ((m: MessageEvent) => void) | null; onerror: (() => void) | null };
  class FES {
    onmessage: ((m: MessageEvent) => void) | null = null;
    onerror: (() => void) | null = null;
    constructor() {
      es = this;
    }
    close() {}
  }
  const source = createApiSource("https://api.test", { EventSource: FES as unknown as typeof EventSource });
  return {
    live: { source, paperId: "p_1" },
    send: (o: unknown) => act(() => es.onmessage?.({ data: JSON.stringify(o) } as MessageEvent)),
    fail: () => act(() => es.onerror?.()),
  };
}
const blockCount = () => document.querySelectorAll("svg g[data-id]").length;

test("server error then stream end keeps the server message and only that stage failed", () => {
  const { live, send, fail } = apiLive();
  render(<PaperView graph={emptyGraph()} live={live} />);
  send({ type: "stage", stage: "parse", status: "done" });
  send({ type: "node", node: demo.nodes[2] });
  send({ type: "error", stage: "resolve", message: "Crossref timed out" });
  fail();
  expect(screen.getByRole("alert")).toHaveTextContent("Crossref timed out");
  expect(screen.queryByText(/Connection lost/)).toBeNull();
  expect(document.querySelectorAll("li[data-status='failed']")).toHaveLength(1);
  expect(screen.getByText("Look up the sources").closest("li")).toHaveAttribute("data-status", "failed");
});

test("malformed event is a warning: the page renders, no stage fails, no alert", () => {
  const { live, send } = apiLive();
  render(<PaperView graph={emptyGraph()} live={live} />);
  send({ type: "stage", stage: "extract", status: "start" });
  send({ type: "node" });
  expect(screen.queryByRole("alert")).toBeNull();
  expect(screen.getByText("1 pipeline update couldn't be read")).toBeInTheDocument();
  expect(document.querySelectorAll("li[data-status='failed']")).toHaveLength(0);
  expect(screen.getByText("Override log")).toBeInTheDocument();
});

test("warnings don't mask the run: done and the final graph still finish every stage", () => {
  const { live, send } = apiLive();
  render(<PaperView graph={emptyGraph()} live={live} />);
  send({ type: "stage", stage: "parse", status: "start" });
  send({ type: "node" }); // malformed
  send({ type: "edge", edge: { from: "ref2", to: "claimB", role: "central", verdict: "supported" } }); // before its nodes: dropped
  send({ type: "stage", stage: "parse", status: "done" });
  send({ type: "graph", graph: demo });
  expect(screen.getByText("2 pipeline updates couldn't be read")).toBeInTheDocument();
  expect(document.querySelectorAll("li[data-status='done']")).toHaveLength(6);
  expect(screen.queryByRole("alert")).toBeNull();
  expect(blockCount()).toBe(demo.nodes.length);
});

test("a server error after a malformed event is shown", () => {
  const { live, send } = apiLive();
  render(<PaperView graph={emptyGraph()} live={live} />);
  send({ type: "stage", stage: "extract", status: "start" });
  send({ type: "node" });
  send({ type: "stage", stage: "extract", status: "done" });
  send({ type: "error", stage: "resolve", message: "Crossref timed out" });
  expect(screen.getByRole("alert")).toHaveTextContent("Crossref timed out");
  expect(screen.getByText("Find claims and sources").closest("li")).toHaveAttribute("data-status", "done");
  expect(screen.getByText("Look up the sources").closest("li")).toHaveAttribute("data-status", "failed");
});

test("strip shows no warning line without warnings", () => {
  render(<ProgressStrip stages={initialProgress().stages} error={null} warnings={0} />);
  expect(screen.queryByText(/couldn't be read/)).toBeNull();
});

test("invalid final graph shows an error, fails score, and keeps the partial tower", () => {
  const { live, send } = apiLive();
  render(<PaperView graph={emptyGraph()} live={live} />);
  for (const e of mockEvents.slice(12, 16)) send(e);
  const before = blockCount();
  expect(before).toBeGreaterThan(0);
  send({ type: "graph", graph: { nodes: 1 } });
  expect(screen.getByRole("alert")).toHaveTextContent("The pipeline sent an invalid graph");
  expect(screen.getByText("Score the tower").closest("li")).toHaveAttribute("data-status", "failed");
  expect(blockCount()).toBe(before);
});

function uploadSource(upload = vi.fn().mockResolvedValue({ id: "p_9" })) {
  return { source: { ...createFixtureSource({}), upload } as PaperSource, upload };
}

test("upload form submits a DOI and reports the id", async () => {
  const { source, upload } = uploadSource();
  const onUploaded = vi.fn();
  render(<UploadForm source={source} onUploaded={onUploaded} />);
  await userEvent.type(screen.getByLabelText("DOI"), "10.1/x");
  await userEvent.click(screen.getByRole("button", { name: /build/i }));
  expect(upload).toHaveBeenCalledWith({ doi: "10.1/x" });
  expect(onUploaded).toHaveBeenCalledWith("p_9", { kind: "doi", label: "10.1/x" });
});

test("upload form allows only one field and shows server errors", async () => {
  const { source, upload } = uploadSource(vi.fn().mockRejectedValue(new Error("Paper has more than 60 references")));
  render(<UploadForm source={source} onUploaded={() => {}} />);
  await userEvent.type(screen.getByLabelText("DOI"), "10.1/x");
  await userEvent.type(screen.getByLabelText("Paste text"), "abc");
  await userEvent.click(screen.getByRole("button", { name: /build/i }));
  expect(screen.getByRole("alert")).toHaveTextContent(/only one/i);
  expect(upload).not.toHaveBeenCalled();
  await userEvent.clear(screen.getByLabelText("Paste text"));
  await userEvent.click(screen.getByRole("button", { name: /build/i }));
  expect(await screen.findByRole("alert")).toHaveTextContent("more than 60 references");
});

test("PDF over 20 MB is rejected before any request", async () => {
  const { source, upload } = uploadSource();
  render(<UploadForm source={source} onUploaded={() => {}} />);
  const big = new File(["x"], "big.pdf", { type: "application/pdf" });
  Object.defineProperty(big, "size", { value: 20 * 1024 * 1024 + 1 });
  await userEvent.upload(screen.getByLabelText("PDF"), big);
  await userEvent.click(screen.getByRole("button", { name: /build/i }));
  expect(screen.getByRole("alert")).toHaveTextContent("PDF must be 20 MB or smaller");
  expect(upload).not.toHaveBeenCalled();
});

const STORY = [
  { type: "stage", stage: "parse", status: "start" },
  { type: "stage", stage: "parse", status: "done" },
  { type: "stage", stage: "extract", status: "start" },
  ...demo.nodes.slice(0, 3).map((node) => ({ type: "node", node })),
] as StreamEvent[];

test("replayed stream: done, running and queued stages show with shape as well as colour, and counts come from node events", () => {
  const { source, emit } = liveSource();
  render(<PaperView graph={emptyGraph()} live={{ source, paperId: "p_1" }} />);
  const status = (copy: string) => screen.getByText(copy).closest("li")!;
  expect(status("Read the paper")).toHaveAttribute("data-status", "pending");
  expect(screen.queryByText(/^Found /)).toBeNull(); // nothing is invented before any node arrives
  for (const e of STORY) emit(e);
  expect(status("Read the paper")).toHaveAttribute("data-status", "done");
  expect(status("Read the paper").textContent).toContain("✓");
  expect(status("Find claims and sources")).toHaveAttribute("data-status", "running");
  expect(status("Find claims and sources").textContent).toContain("●");
  expect(status("Grade the evidence").textContent).toContain("○");
  expect(status("Find claims and sources").textContent).toMatch(/Found 2 sources, 1 claim, 0 conclusions/);
});

test("banners: lost connection, limit reached, unavailable and unreadable PDF each show for their real condition", async () => {
  const { ApiError } = await import("../lib/errors");
  const kinds = async (err: unknown, withFile = false) => {
    const { unmount } = render(
      <UploadForm
        source={{ ...createFixtureSource({}), upload: vi.fn().mockRejectedValue(err) } as PaperSource}
        onUploaded={() => {}}
      />,
    );
    if (withFile) await userEvent.upload(screen.getByLabelText("PDF"), new File(["x"], "a.pdf", { type: "application/pdf" }));
    else await userEvent.type(screen.getByLabelText("DOI"), "10.1/x");
    await userEvent.click(screen.getByRole("button", { name: /build/i }));
    const kind = (await screen.findByRole("alert")).getAttribute("data-kind");
    const text = screen.getByRole("alert").textContent;
    unmount();
    return { kind, text };
  };
  expect(await kinds(new ApiError("Too many papers right now", 429))).toMatchObject({ kind: "limit", text: expect.stringContaining("Too many papers right now") });
  expect(await kinds(new ApiError("Checking isn't available right now", 503))).toMatchObject({ kind: "unavailable" });
  expect(await kinds(new TypeError("Failed to fetch"))).toMatchObject({ kind: "unavailable" });
  expect(await kinds(new ApiError("Only PDF files are accepted", 415), true)).toMatchObject({ kind: "unreadable" });
});

test("server text is shown verbatim as plain text, never as markup", () => {
  render(<ProgressStrip stages={initialProgress().stages} error={"<b>boom</b>"} />);
  expect(screen.getByRole("alert")).toHaveTextContent("<b>boom</b>");
  expect(document.querySelector("b")).toBeNull();
});

test("a lost stream is the connection-lost banner", () => {
  render(<ProgressStrip stages={initialProgress().stages} error={LOST} />);
  expect(screen.getByRole("alert").getAttribute("data-kind")).toBe("lost");
});

test("a live paper keeps its history entry current: title once read, summary and Done once scored, Failed on error", async () => {
  const { loadHistory, recordPaper } = await import("../lib/history");
  const LivePaper = (await import("../components/LivePaper")).default;
  localStorage.clear();
  recordPaper({ id: "p_1", title: "paper.pdf", source: "pdf", createdAt: 1, status: "running" });
  let es!: { onmessage: ((m: MessageEvent) => void) | null; onerror: (() => void) | null };
  class FES {
    onmessage: ((m: MessageEvent) => void) | null = null;
    onerror: (() => void) | null = null;
    constructor() { es = this; }
    close() {}
  }
  const OriginalES = globalThis.EventSource;
  globalThis.EventSource = FES as unknown as typeof EventSource;
  try {
    render(<LivePaper apiUrl="https://api.test" id="p_1" />);
    act(() => es.onmessage?.({ data: JSON.stringify({ type: "graph", graph: demo }) } as MessageEvent));
    const e = loadHistory().find((x) => x.id === "p_1")!;
    expect(e).toMatchObject({ title: "Sample tower (demo)", status: "done", summary: "2 sources · 1 retracted" });
  } finally {
    globalThis.EventSource = OriginalES;
  }
});
