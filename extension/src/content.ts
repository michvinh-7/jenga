// Injected into the page only when the user asks for a check (activeTab).
import { applyHighlights, clearHighlights, MARK_ATTR, MARK_CLASS } from "./highlight";
import type { Message } from "./state";

declare global {
  interface Window {
    __toppleLive?: boolean;
  }
}

if (!window.__toppleLive) {
  window.__toppleLive = true;
  let checked: Range | null = null;  // the selection that was sent for checking

  chrome.runtime.onMessage.addListener((msg: Message, _sender, reply) => {
    if (msg.type === "topple:capture") {
      clearHighlights(document);
      const sel = window.getSelection();
      checked = sel && sel.rangeCount > 0 ? sel.getRangeAt(0).cloneRange() : null;
      reply({ text: checked ? checked.toString() : "" });
    } else if (msg.type === "topple:highlight") {
      clearHighlights(document);
      reply({ outcome: checked ? applyHighlights(checked, msg.text, msg.claims) : "changed" });
      window.getSelection()?.removeAllRanges();  // so the colours show instead of the selection
    } else if (msg.type === "topple:clear-highlights") {
      clearHighlights(document);
    }
    return false;
  });

  // Clicking a highlight shows that claim's evidence in the side panel.
  document.addEventListener("click", (e) => {
    const mark = (e.target as Element | null)?.closest?.(`mark.${MARK_CLASS}`);
    const claimId = mark?.getAttribute(MARK_ATTR);
    if (claimId) void chrome.runtime.sendMessage({ type: "topple:focus-claim", claimId } satisfies Message);
  }, true);
}
