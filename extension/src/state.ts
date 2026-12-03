// What the side panel shows. The background writes it to chrome.storage.session; the panel renders it.
import type { CheckResponse } from "./api";
import type { HighlightClaim, HighlightOutcome } from "./highlight";

export type LiveState =
  | { status: "idle" }
  | { status: "checking"; text: string; tabId: number | null; runId: number; startedAt?: number }
  | { status: "done"; text: string; tabId: number | null; runId: number; result: CheckResponse; highlight?: HighlightOutcome; demo?: Demo; saved?: { at: number } }
  | { status: "error"; text: string; tabId: number | null; runId: number; message: string };

/** Set when the panel shows the bundled sample instead of a live check. */
export interface Demo {
  illustrative: boolean;
  note: string;
}

export const STATE_KEY = "live";
export const IDLE: LiveState = { status: "idle" };

/** Messages between the extension's parts. */
export type Message =
  | { type: "topple:capture" }
  | { type: "topple:check-text"; text: string }
  | { type: "topple:focus-claim"; claimId: string }
  | { type: "topple:highlight"; text: string; claims: HighlightClaim[] }
  | { type: "topple:clear-highlights" };

export type { HighlightOutcome };

/** The parts of a result the page needs to highlight it. */
export function highlightMessage(text: string, result: CheckResponse): Message {
  return { type: "topple:highlight", text, claims: result.claims.map(({ id, span, verdict }) => ({ id, span, verdict })) };
}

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
    await deps.setState({ status: "checking", text, tabId, runId, startedAt: Date.now() });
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
