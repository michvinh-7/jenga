import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test } from "vitest";
import LivePaper from "../components/LivePaper";
import { recordPaper } from "../lib/history";
import { demo } from "./fixtures";


let es: { onmessage: ((m: MessageEvent) => void) | null };
class FakeEventSource {
  onmessage: ((m: MessageEvent) => void) | null = null;
  onerror: (() => void) | null = null;
  constructor() { es = this; }
  close() {}
}
const Original = globalThis.EventSource;
beforeEach(() => {
  localStorage.clear();
  globalThis.EventSource = FakeEventSource as unknown as typeof EventSource;
});
afterEach(() => { globalThis.EventSource = Original; });

const heading = () => screen.getByRole("heading", { level: 1 });
const send = (title: string) =>
  act(() => es.onmessage?.({ data: JSON.stringify({ type: "graph", graph: { ...demo, paper: { id: "p_1", title } } }) } as MessageEvent));

test("the page is headed by the paper's title once it arrives, with the id still shown", () => {
  render(<LivePaper apiUrl="https://api.test" id="p_1" />);
  expect(heading()).toHaveTextContent("Paper");
  send("Hydroxychloroquine for prophylaxis of COVID-19");
  expect(heading()).toHaveTextContent("Hydroxychloroquine for prophylaxis of COVID-19");
  expect(screen.getByText("p_1")).toBeInTheDocument();
});

test("a paper opened from history shows its title straight away", () => {
  recordPaper({ id: "p_1", title: "A title kept on this device", source: "pdf", createdAt: 1, status: "done" });
  render(<LivePaper apiUrl="https://api.test" id="p_1" />);
  expect(heading()).toHaveTextContent("A title kept on this device");
});

test("a title is shown as plain text", () => {
  render(<LivePaper apiUrl="https://api.test" id="p_1" />);
  send("<b>bold</b> claims");
  expect(heading()).toHaveTextContent("<b>bold</b> claims");
  expect(heading().querySelector("b")).toBeNull();
});
