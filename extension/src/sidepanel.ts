// Side panel: shows the current check and lets the user paste text to check.
import { MAX_TEXT_CHARS } from "./api";
import type { ClaimResult } from "./api";
import { renderState } from "./render";
import { renderTower } from "./tower";
import { IDLE, STATE_KEY, type LiveState, type Message } from "./state";

const results = document.getElementById("results")!;
const form = document.getElementById("paste-form") as HTMLFormElement;
const input = document.getElementById("paste") as HTMLTextAreaElement;
const button = document.getElementById("check") as HTMLButtonElement;
document.getElementById("open-settings")!.addEventListener("click", () => void chrome.runtime.openOptionsPage());
input.maxLength = MAX_TEXT_CHARS;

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

function show(): void {
  renderState(results, state, focused, mountTower);
  button.disabled = state.status === "checking";
  if (focused) document.getElementById(`claim-${focused}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
}

form.addEventListener("submit", (e) => {
  e.preventDefault();
  if (!input.value.trim()) return;
  void chrome.runtime.sendMessage({ type: "topple:check-text", text: input.value } satisfies Message);
});

chrome.storage.session.onChanged.addListener((changes) => {
  const change = changes[STATE_KEY];
  if (!change) return;
  const next = (change.newValue as LiveState | undefined) ?? IDLE;
  if (!("runId" in next) || !("runId" in state) || next.runId !== state.runId) {  // a new check
    focused = null;
    pulls = new Map();
  }
  state = next;
  show();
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
