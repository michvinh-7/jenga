import { useSyncExternalStore } from "react";

/** Below this width the tower switches to the phone layout. */
export const COMPACT_BELOW = 640;
const QUERY = `(max-width: ${COMPACT_BELOW - 1}px)`;

const supported = () => typeof window !== "undefined" && typeof window.matchMedia === "function";

function subscribe(onChange: () => void): () => void {
  if (!supported()) return () => {};
  const mq = window.matchMedia(QUERY);
  mq.addEventListener("change", onChange);
  return () => mq.removeEventListener("change", onChange);
}

/** True on phones. The server and the first client render say false (desktop), so hydration always matches. */
export function useCompact(): boolean {
  return useSyncExternalStore(
    subscribe,
    () => supported() && window.matchMedia(QUERY).matches,
    () => false,
  );
}
