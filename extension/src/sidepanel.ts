// Side panel: shows the current check and lets the user paste text to check.
import { MAX_TEXT_CHARS } from "./api";
import type { ClaimResult } from "./api";
import { clearHistory, deleteCheck, HISTORY_KEY, loadHistory } from "./history";
import { renderHistory } from "./historyView";
import { loadSample } from "./sample";
import { renderState, tickElapsed } from "./render";
import { followTheme } from "./settings";
import { renderTower } from "./tower";
import { IDLE, STATE_KEY, type LiveState, type Message } from "./state";

const results = document.getElementById("results")!;
const form = document.getElementById("paste-form") as HTMLFormElement;
const input = document.getElementById("paste") as HTMLTextAreaElement;
const button = document.getElementById("check") as HTMLButtonElement;
document.getElementById("open-settings")!.addEventListener("click", () => void chrome.runtime.openOptionsPage());
input.maxLength = MAX_TEXT_CHARS;
followTheme(document);

let state: LiveState = IDLE;
let focused: string | null = null;
let pulls = new Map<string, Set<string>>();  // claim id -> pulled source ids, for the current check

function mountTower(host: HTMLElement, claim: ClaimResult): void {
  const set = pulls.get(claim.id) ?? new Set<string>();
  pulls.set(claim.id, set);
  const draw = (previous?: Parameters<typeof renderTower>[4]) => {
    const view = renderTower(host, claim, set, (id) => {
      if (set.has(id)) set.delete(id);
      else set.add(id);
      draw(view.claim.state);
    }, previous);
  };
  draw();
}

function apply(next: LiveState): void {
  if (!("runId" in next) || !("runId" in state) || next.runId !== state.runId) {  // a new check
    focused = null;
    pulls = new Map();
  }
  state = next;
  show();
}

const checkText = (text: string) => void chrome.runtime.sendMessage({ type: "topple:check-text", text } satisfies Message);

let ticker: number | undefined;

function show(): void {
  renderState(results, state, { focusedClaim: focused, mountTower, onRetry: checkText });
  button.disabled = state.status === "checking";
  button.textContent = state.status === "checking" ? "Checking\u2026" : "Check claims";
  window.clearInterval(ticker);
  if (state.status === "checking") ticker = window.setInterval(() => tickElapsed(results), 1000);
  if (focused) document.getElementById(`claim-${focused}`)?.scrollIntoView({ behavior: "smooth", block: "start" });
}

form.addEventListener("submit", (e) => {
  e.preventDefault();
  if (input.value.trim()) checkText(input.value);
});

// Past checks: a view over the panel. Reopening one shows the saved result; nothing is sent anywhere.
const past = document.getElementById("history")!;
const historyButton = document.getElementById("open-history")!;
let savedRun = 0;

function showHistoryView(open: boolean): void {
  past.hidden = !open;
  form.hidden = open;
  results.hidden = open;
  historyButton.setAttribute("aria-expanded", String(open));
}

async function drawHistory(): Promise<void> {
  renderHistory(past, await loadHistory(chrome.storage.local), {
    onOpen: (e) => {
      showHistoryView(false);
      input.value = e.text;
      apply({ status: "done", text: e.text, tabId: null, runId: -(1_000_000 + ++savedRun), result: e.result, saved: { at: e.at } });
      window.scrollTo(0, 0);
    },
    onDelete: (id) => void deleteCheck(chrome.storage.local, id),
    onClear: () => void clearHistory(chrome.storage.local),
  });
}

historyButton.addEventListener("click", async () => {
  if (!past.hidden) return showHistoryView(false);
  await drawHistory();
  showHistoryView(true);
});

chrome.storage.local.onChanged.addListener((changes) => {
  if (changes[HISTORY_KEY] && !past.hidden) void drawHistory();
});

chrome.storage.session.onChanged.addListener((changes) => {
  const change = changes[STATE_KEY];
  if (!change) return;
  showHistoryView(false);  // a check started from a page: show it
  apply((change.newValue as LiveState | undefined) ?? IDLE);
});

// Demo mode: the bundled sample, shown in this panel only (no server, nothing stored).
let sampleRun = 0;
document.getElementById("try-sample")!.addEventListener("click", async () => {
  try {
    const sample = await loadSample();
    input.value = sample.text;
    apply({ status: "done", text: sample.text, tabId: null, runId: -(++sampleRun), result: sample.result,
      demo: { illustrative: sample.illustrative, note: sample.note } });
  } catch (e) {
    apply({ status: "error", text: "", tabId: null, runId: -(++sampleRun), message: e instanceof Error ? e.message : String(e) });
  }
});

chrome.runtime.onMessage.addListener((msg: Message) => {
  if (msg.type === "topple:focus-claim") {
    focused = msg.claimId;
    show();
  }
  return false;
});

void chrome.storage.session.get(STATE_KEY).then((got) => {
  state = (got[STATE_KEY] as LiveState | undefined) ?? IDLE;
  show();
});
