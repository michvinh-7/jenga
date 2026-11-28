import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import PaperView from "../components/PaperView";
import ProgressStrip from "../components/ProgressStrip";
import UploadForm from "../components/UploadForm";
import type { PipelineEvent } from "../lib/events";
import { createFixtureSource, LOST, type PaperSource } from "../lib/source";
import { demo, emptyGraph, mockEvents } from "./fixtures";

test("error event marks the stage failed and keeps the tower", () => {
  render(
    <ProgressStrip
      stages={{ parse: "done", extract: "done", resolve: "failed", check: "pending", grade: "pending", score: "pending" }}
      error="Crossref timed out"
    />,
  );
  expect(screen.getByText(/resolve/i).closest("li")).toHaveAttribute("data-status", "failed");
  expect(screen.getByRole("alert")).toHaveTextContent("Crossref timed out");
});

function liveSource(over: Partial<PaperSource> = {}) {
  let on: (e: PipelineEvent) => void = () => {};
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
  return { source, emit: (e: PipelineEvent) => act(() => on(e)), unsubscribe };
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
  expect(screen.getByText(/extract/i).closest("li")).toHaveAttribute("data-status", "failed");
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
  expect(persist).toHaveBeenCalledWith("p_1", { type: "pull", id: "ref2" });
  expect(await screen.findByText("Couldn't save change: offline")).toBeInTheDocument();
  unmount();
  expect(unsubscribe).toHaveBeenCalled();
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
  expect(onUploaded).toHaveBeenCalledWith("p_9");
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
