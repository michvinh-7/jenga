import type { ClaimKind, State } from "@topple/core";

export interface StateStyle {
  fill: string;
  /** Second colour of the hatch; present only with `pattern: "hatch"`. */
  stripe?: string;
  pattern: "none" | "hatch";
  outline: boolean;
  opacity: number;
}

export type Theme = "dark" | "light";

/** Block fills per theme. Values come from the mockup tokens and mirror the --block-* properties in app/globals.css. */
const PALETTE = {
  dark: { holds: "#5fbf8a", wobbling: "#e0b023", fallen: "#ef6a5e", unscored: "#a3acbc", stripe: "#8b95a8", own: "#8ea3c4", ink: "#0b0f17" },
  light: { holds: "#4fae7b", wobbling: "#e0b023", fallen: "#e5594f", unscored: "#b4bccb", stripe: "#9aa4b6", own: "#8ea3c4", ink: "#121826" },
} as const;

/** Text colour for every block body: always ink, so contrast never depends on state. */
export function inkFor(theme: Theme): string {
  return PALETTE[theme].ink;
}

/**
 * Rendering semantics for a block:
 * - `fill` is the block's colour.
 * - `pattern: "hatch"` means the body is drawn with the hatch pattern in `fill` instead of solid.
 * - `stripe` is the hatch stripe colour; the text must stay readable over both `fill` and `stripe`.
 * - `outline: true` means the hatched body also gets a dashed outline (floating).
 * - `opacity` applies to the whole block (excluded is dimmed to 0.35).
 * Own-data claims are always one solid colour, whatever the state (still dimmed when excluded).
 */
export function stateStyle(state: State, kind: ClaimKind | undefined, theme: Theme): StateStyle {
  const c = PALETTE[theme];
  const opacity = state === "excluded" ? 0.35 : 1;
  if (kind === "own_data") return { fill: c.own, pattern: "none", outline: false, opacity };
  switch (state) {
    case "stable": return { fill: c.holds, pattern: "none", outline: false, opacity };
    case "wobbling": return { fill: c.wobbling, pattern: "none", outline: false, opacity };
    case "fallen": return { fill: c.fallen, pattern: "none", outline: false, opacity };
    case "unscored":
    case "unresolved": return { fill: c.unscored, stripe: c.stripe, pattern: "hatch", outline: false, opacity };
    case "floating": return { fill: c.unscored, stripe: c.stripe, pattern: "hatch", outline: true, opacity };
    case "excluded": return { fill: c.unscored, pattern: "none", outline: false, opacity };
  }
}
