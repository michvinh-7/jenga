// The saved-checks list. Pure DOM like render.ts; saved text is only ever set as textContent.
import { snippet, when, type HistoryEntry } from "./history";
import { summary } from "./render";

export interface HistoryHandlers {
  onOpen: (entry: HistoryEntry) => void;
  onDelete: (id: string) => void;
  onClear: () => void;
}

export function renderHistory(root: HTMLElement, entries: HistoryEntry[], on: HistoryHandlers): void {
  const doc = root.ownerDocument;
  const make = <K extends keyof HTMLElementTagNameMap>(tag: K, cls: string, text?: string) => {
    const node = doc.createElement(tag);
    node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const press = (cls: string, text: string, action: () => void) => {
    const b = make("button", cls, text);
    b.type = "button";
    b.addEventListener("click", action);
    return b;
  };

  root.replaceChildren(make("h2", "history-title", "Past checks"));
  root.append(make("p", "history-where", "Saved only in this browser. The last 20 checks are kept."));
  if (entries.length === 0) {
    root.append(make("p", "history-empty", "No saved checks yet. Finished checks appear here."));
    return;
  }
  const list = make("ul", "history-list");
  for (const e of entries) {
    const item = make("li", "history-item");
    const open = press("history-open", "", () => on.onOpen(e));
    open.append(make("span", "history-text", snippet(e.text)),
      make("span", "history-meta", `${when(e.at)} · ${summary(e.result.claims)}`));
    const del = press("history-delete", "×", () => on.onDelete(e.id));
    del.setAttribute("aria-label", `Delete the check from ${when(e.at)}`);
    del.title = "Delete";
    item.append(open, del);
    list.append(item);
  }
  let armed = false;
  const clear = press("button quiet history-clear", "Clear all", () => {
    if (armed) return on.onClear();
    armed = true;
    clear.textContent = "Click again to clear all";
  });
  root.append(list, clear);
}
