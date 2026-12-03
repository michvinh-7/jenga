// @vitest-environment jsdom
import { describe, expect, it } from "vitest";

import { clearHistory, deleteCheck, loadHistory, MAX_HISTORY, saveCheck, snippet, type Area } from "../src/history";
import { renderHistory } from "../src/historyView";
import { renderState } from "../src/render";
import { RESPONSE, TEXT } from "./fixtures";

function memory(initial: Record<string, unknown> = {}): Area & { data: Record<string, unknown> } {
  const data = { ...initial };
  return {
    data,
    get: async (k) => (k in data ? { [k]: structuredClone(data[k]) } : {}),
    set: async (items) => void Object.assign(data, structuredClone(items)),
    remove: async (k) => void delete data[k],
  };
}

describe("saved checks", () => {
  it("keeps a finished check, newest first", async () => {
    const area = memory();
    await saveCheck(area, "first", RESPONSE, 1000);
    await saveCheck(area, "second", RESPONSE, 2000);
    const list = await loadHistory(area);
    expect(list.map((e) => e.text)).toEqual(["second", "first"]);
    expect(list[0].at).toBe(2000);
    expect(list[0].result).toEqual(RESPONSE);
  });

  it(`keeps only the last ${MAX_HISTORY}`, async () => {
    const area = memory();
    for (let i = 0; i < MAX_HISTORY + 3; i++) await saveCheck(area, `t${i}`, RESPONSE, i);
    const list = await loadHistory(area);
    expect(MAX_HISTORY).toBe(20);
    expect(list).toHaveLength(20);
    expect(list[0].text).toBe("t22");
    expect(list[19].text).toBe("t3");
  });

  it("gives every entry its own id, even in the same millisecond", async () => {
    const area = memory();
    await Promise.all([saveCheck(area, "a", RESPONSE, 5), saveCheck(area, "b", RESPONSE, 5)]);
    const list = await loadHistory(area);
    expect(new Set(list.map((e) => e.id)).size).toBe(2);
  });

  it("checking the same text again replaces the older copy", async () => {
    const area = memory();
    await saveCheck(area, "same", RESPONSE, 1);
    await saveCheck(area, "other", RESPONSE, 2);
    await saveCheck(area, "same", RESPONSE, 3);
    expect((await loadHistory(area)).map((e) => [e.text, e.at])).toEqual([["same", 3], ["other", 2]]);
  });

  it("does not save a run that found no claims", async () => {
    const area = memory();
    await saveCheck(area, "opinions only", { claims: [] }, 1);
    expect(await loadHistory(area)).toEqual([]);
  });

  it("deletes one or all", async () => {
    const area = memory();
    await saveCheck(area, "a", RESPONSE, 1);
    await saveCheck(area, "b", RESPONSE, 2);
    const [b] = await loadHistory(area);
    await deleteCheck(area, b.id);
    expect((await loadHistory(area)).map((e) => e.text)).toEqual(["a"]);
    await clearHistory(area);
    expect(await loadHistory(area)).toEqual([]);
    expect(area.data).toEqual({});
  });

  it("ignores damaged storage instead of breaking the panel", async () => {
    expect(await loadHistory(memory({ history: "nonsense" }))).toEqual([]);
    const area = memory({ history: [null, { id: "x" }, { id: "y", at: 1, text: "ok", result: RESPONSE }] });
    expect((await loadHistory(area)).map((e) => e.id)).toEqual(["y"]);
  });

  it("never throws when storage is full or broken: the check itself must not suffer", async () => {
    const area = memory();
    area.set = async () => { throw new Error("QUOTA_BYTES quota exceeded"); };
    await expect(saveCheck(area, "a", RESPONSE, 1)).resolves.toBeUndefined();
  });

  it("shortens long text to one line", () => {
    expect(snippet("  one\n\ntwo   three ")).toBe("one two three");
    const long = snippet("word ".repeat(60));
    expect(long.length).toBeLessThanOrEqual(91);
    expect(long.endsWith("…")).toBe(true);
  });
});

describe("the history list", () => {
  const entry = { id: "e1", at: Date.UTC(2026, 11, 3, 19, 40), text: TEXT, result: RESPONSE };
  const handlers = () => {
    const calls: string[] = [];
    return { calls, onOpen: (e: { id: string }) => calls.push(`open ${e.id}`),
      onDelete: (id: string) => calls.push(`delete ${id}`), onClear: () => calls.push("clear") };
  };

  it("shows each check's text, date and verdict counts, and says where it is kept", () => {
    const root = document.createElement("section");
    renderHistory(root, [entry], handlers());
    expect(root.querySelector(".history-text")?.textContent).toContain("AI tutoring improves");
    expect(root.querySelector(".history-meta")?.textContent).toMatch(/Dec 3/);
    expect(root.querySelector(".history-meta")?.textContent).toContain("supported");
    expect(root.textContent).toContain("Saved only in this browser");
  });

  it("opens and deletes", () => {
    const root = document.createElement("section");
    const h = handlers();
    renderHistory(root, [entry], h);
    (root.querySelector(".history-open") as HTMLButtonElement).click();
    const del = root.querySelector(".history-delete") as HTMLButtonElement;
    expect(del.getAttribute("aria-label")).toContain("Delete");
    del.click();
    expect(h.calls).toEqual(["open e1", "delete e1"]);
  });

  it("clears everything only on a second click", () => {
    const root = document.createElement("section");
    const h = handlers();
    renderHistory(root, [entry], h);
    const clear = root.querySelector(".history-clear") as HTMLButtonElement;
    clear.click();
    expect(h.calls).toEqual([]);
    expect(clear.textContent).toContain("Click again");
    clear.click();
    expect(h.calls).toEqual(["clear"]);
  });

  it("says so when there is nothing saved", () => {
    const root = document.createElement("section");
    renderHistory(root, [], handlers());
    expect(root.textContent).toContain("No saved checks yet");
    expect(root.querySelector(".history-clear")).toBeNull();
  });

  it("sets saved text as text, never as markup", () => {
    const root = document.createElement("section");
    renderHistory(root, [{ ...entry, text: "<img src=x onerror=alert(1)>" }], handlers());
    expect(root.querySelector("img")).toBeNull();
  });
});

describe("a reopened check", () => {
  it("is labelled as saved, not live", () => {
    const r = document.createElement("main");
    renderState(r, { status: "done", text: TEXT, tabId: null, runId: -1, result: RESPONSE, saved: { at: Date.UTC(2026, 11, 3, 19, 40) } });
    const note = r.querySelector(".notice.saved")?.textContent ?? "";
    expect(note).toContain("Saved check from");
    expect(note).toContain("Dec 3");
    expect(note).toContain("not rerun");
    expect(r.querySelectorAll("article.claim").length).toBe(RESPONSE.claims.length);
  });
});
