// What the side panel shows. The background writes it to chrome.storage.session; the panel renders it.
import type { CheckResponse } from "./api";

export type LiveState =
  | { status: "idle" }
  | { status: "checking"; text: string; tabId: number | null; runId: number }
  | { status: "done"; text: string; tabId: number | null; runId: number; result: CheckResponse }
  | { status: "error"; text: string; tabId: number | null; runId: number; message: string };

export const STATE_KEY = "live";
export const IDLE: LiveState = { status: "idle" };

/** Messages between the extension's parts. */
export type Message =
  | { type: "topple:capture" }
  | { type: "topple:check-text"; text: string }
  | { type: "topple:focus-claim"; claimId: string };

export type Deps = {
  setState: (s: LiveState) => Promise<void>;
  check: (text: string, signal: AbortSignal) => Promise<CheckResponse>;
  /** Called once a check is done, with the tab its text came from (null for pasted text). */
  onDone?: (state: Extract<LiveState, { status: "done" }>) => Promise<void> | void;
};

/** Runs checks one at a time: a new check aborts the one in flight, and a stale result is never shown. */
export function createChecker(deps: Deps) {
  let current = 0;
  let inFlight: AbortController | null = null;

  return async function run(text: string, tabId: number | null): Promise<LiveState> {
    const runId = ++current;
    inFlight?.abort();
    const ctrl = new AbortController();
    inFlight = ctrl;
    await deps.setState({ status: "checking", text, tabId, runId });
    let next: LiveState;
    try {
      const result = await deps.check(text, ctrl.signal);
      next = { status: "done", text, tabId, runId, result };
    } catch (e) {
      if (runId !== current) return { status: "idle" };  // superseded: aborted on purpose
      next = { status: "error", text, tabId, runId, message: e instanceof Error ? e.message : String(e) };
    }
    if (runId !== current) return { status: "idle" };
    inFlight = null;
    await deps.setState(next);
    if (next.status === "done") await deps.onDone?.(next);
    return next;
  };
}
