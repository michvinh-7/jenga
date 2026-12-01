import { describe, expect, it, vi } from "vitest";

import type { CheckResponse } from "../src/api";
import { createChecker, type LiveState } from "../src/state";
import { RESPONSE } from "./fixtures";

function deferred<T>() {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

describe("createChecker", () => {
  it("goes checking -> done and reports the finished check", async () => {
    const states: LiveState[] = [];
    const onDone = vi.fn();
    const run = createChecker({ setState: async (s) => { states.push(s); }, check: async () => RESPONSE, onDone });
    await run("text", 7);
    expect(states.map((s) => s.status)).toEqual(["checking", "done"]);
    expect(onDone).toHaveBeenCalledWith(expect.objectContaining({ status: "done", tabId: 7, result: RESPONSE }));
  });

  it("shows an error message", async () => {
    const states: LiveState[] = [];
    const run = createChecker({ setState: async (s) => { states.push(s); }, check: async () => { throw new Error("nope"); } });
    await run("text", null);
    expect(states.at(-1)).toMatchObject({ status: "error", message: "nope" });
  });

  it("a newer check aborts the older one, whose result is never shown", async () => {
    const states: LiveState[] = [];
    const first = deferred<CheckResponse>();
    const signals: AbortSignal[] = [];
    const answers = [() => first.promise, async () => ({ claims: [] })];
    const run = createChecker({
      setState: async (s) => { states.push(s); },
      check: (_t, signal) => { signals.push(signal); return answers.shift()!(); },
    });
    const a = run("old", 1);
    await Promise.resolve();
    await run("new", 1);
    expect(signals[0].aborted).toBe(true);
    first.resolve(RESPONSE);  // arrives late
    await a;
    const done = states.filter((s) => s.status === "done");
    expect(done).toHaveLength(1);
    expect(done[0]).toMatchObject({ text: "new", result: { claims: [] } });
    expect(states.at(-1)).toMatchObject({ status: "done", text: "new" });
  });
});
