import type { ClaimKind, State } from "@jenga/core";

export interface StateStyle {
  fill: string;
  pattern: "none" | "hatch";
  outline: boolean;
  opacity: number;
}

const GREEN = "#2e9d5b";
const YELLOW = "#e0b023";
const RED = "#d64541";
const GREY = "#9aa0a6";
const SLATE = "#5b6b7f";

/**
 * Rendering semantics for a block:
 * - `fill` is the block's colour.
 * - `pattern: "hatch"` means the body is drawn with the hatch pattern in `fill` instead of solid.
 * - `outline: true` means no filled body, only a stroke in `fill` colour (floating).
 * - `opacity` applies to the whole block (excluded is dimmed to 0.35).
 * Own-data claims are always solid slate, whatever the state (still dimmed when excluded).
 */
export function stateStyle(state: State, kind?: ClaimKind): StateStyle {
  const opacity = state === "excluded" ? 0.35 : 1;
  if (kind === "own_data") return { fill: SLATE, pattern: "none", outline: false, opacity };
  switch (state) {
    case "stable": return { fill: GREEN, pattern: "none", outline: false, opacity };
    case "wobbling": return { fill: YELLOW, pattern: "none", outline: false, opacity };
    case "fallen": return { fill: RED, pattern: "none", outline: false, opacity };
    case "unscored":
    case "unresolved": return { fill: GREY, pattern: "hatch", outline: false, opacity };
    case "floating": return { fill: GREY, pattern: "hatch", outline: true, opacity };
    case "excluded": return { fill: GREY, pattern: "none", outline: false, opacity };
  }
}
