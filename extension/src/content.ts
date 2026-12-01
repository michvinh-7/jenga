// Injected into the page only when the user asks for a check (activeTab).
import type { Message } from "./state";

declare global {
  interface Window {
    __toppleLive?: boolean;
  }
}

if (!window.__toppleLive) {
  window.__toppleLive = true;
  chrome.runtime.onMessage.addListener((msg: Message, _sender, reply) => {
    if (msg.type === "topple:capture") {
      const sel = window.getSelection();
      reply({ text: sel && sel.rangeCount > 0 ? sel.getRangeAt(0).toString() : "" });
    }
    return false;
  });
}
