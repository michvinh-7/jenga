// Service worker: the right-click menu and shortcut, the API call, and the shared state.
import { checkClaims } from "./api";
import { saveCheck } from "./history";
import { stripMarkdown } from "./markdown";
import { loadSettings } from "./settings";
import { createChecker, highlightMessage, IDLE, STATE_KEY, type HighlightOutcome, type LiveState, type Message } from "./state";

const MENU_ID = "topple-check";

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({ id: MENU_ID, title: "Check claims with Topple", contexts: ["selection"] });
  void chrome.storage.session.set({ [STATE_KEY]: IDLE });
});
void chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true });

const setState = (s: LiveState) => chrome.storage.session.set({ [STATE_KEY]: s });

const run = createChecker({
  setState,
  check: async (text, signal) => checkClaims(await loadSettings(), text, fetch, signal),
  onDone: async (done) => {
    await saveCheck(chrome.storage.local, done.text, done.result, Date.now());
    if (done.tabId === null) return;  // pasted into the panel: nothing on a page to mark
    let outcome: HighlightOutcome = "changed";
    try {
      const reply = await chrome.tabs.sendMessage(done.tabId, highlightMessage(done.text, done.result));
      outcome = (reply as { outcome?: HighlightOutcome } | undefined)?.outcome ?? "changed";
    } catch {
      // the tab navigated or closed
    }
    // Only if this check is still the one shown.
    const now = (await chrome.storage.session.get(STATE_KEY))[STATE_KEY] as LiveState | undefined;
    if (now?.status === "done" && now.runId === done.runId) await setState({ ...done, highlight: outcome });
  },
});

/** The selected text exactly as the page has it, read by a content script injected on demand
 * (activeTab: no standing access to any site). Falls back to Chrome's copy of the selection. */
async function captureSelection(tabId: number, fallback: string): Promise<string> {
  try {
    await chrome.scripting.executeScript({ target: { tabId }, files: ["content.js"] });
    const reply = await chrome.tabs.sendMessage(tabId, { type: "topple:capture" } satisfies Message);
    const text = (reply as { text?: unknown } | undefined)?.text;
    if (typeof text === "string" && text.trim()) return text;
  } catch {
    // pages Chrome won't script (chrome://, the Web Store, PDFs): use the menu's copy
  }
  return fallback;
}

async function checkTab(tab: chrome.tabs.Tab | undefined, fallback = ""): Promise<void> {
  if (tab?.id === undefined) return;
  const text = await captureSelection(tab.id, fallback);
  await run(text, tab.id);
}

chrome.contextMenus.onClicked.addListener((info, tab) => {
  if (info.menuItemId !== MENU_ID || tab?.id === undefined) return;
  void chrome.sidePanel.open({ tabId: tab.id });  // first, while the click still counts as a gesture
  void checkTab(tab, info.selectionText ?? "");
});

chrome.commands.onCommand.addListener((command, tab) => {
  if (command !== "check-selection" || tab?.id === undefined) return;
  void chrome.sidePanel.open({ tabId: tab.id });
  void checkTab(tab);
});

chrome.runtime.onMessage.addListener((msg: Message, sender) => {
  if (msg.type === "topple:check-text" && !sender.tab) void run(stripMarkdown(msg.text), null);  // pasted in the panel: drop markdown, math and link chips
  return false;
});
