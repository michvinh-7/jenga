// The mini tower: a claim's block on top of its source blocks. Pull a source to see whether the
// claim wobbles or falls if that source failed (a pulled block scores 0, as in the web tower: it
// simulates a bad source, it doesn't just remove one). Scores come from @topple/core, the same engine as the web
// tower, so a pull here gives exactly the number the full tower would.
import { computeStability } from "@topple/core/src/stability";
import type { State } from "@topple/core/src/types";

import type { ClaimResult, ClaimVerdict } from "./api";
import { pct, sourcesOf, VERDICT_LABEL } from "./render";

/** Same mapping as the server's claims.VERDICT_BY_STATE. */
export function verdictFor(state: State): ClaimVerdict {
  if (state === "stable") return "supported";
  if (state === "wobbling") return "shaky";
  if (state === "fallen") return "unsupported";
  return "unverified";
}

export interface BlockView {
  id: string;
  label: string;
  state: State;
  score: number | null;
  pulled: boolean;
  origin?: "named" | "found";
  role?: "central" | "context";
}

export interface TowerView {
  claim: BlockView & { verdict: ClaimVerdict };
  sources: BlockView[];
  /** One sentence on what the pulls did, or null with nothing pulled. */
  whatIf: string | null;
}

export function towerView(claim: ClaimResult, pulled: ReadonlySet<string>): TowerView {
  const sources = sourcesOf(claim);
  const ids = new Set(sources.map((s) => s.node.id));
  const live = [...pulled].filter((id) => ids.has(id));
  const res = computeStability({ ...claim.graph, overrides: claim.graph.overrides ?? [], pulled: live });
  const top = res[claim.id];
  const verdict = verdictFor(top.state);
  const names = sources.filter((s) => pulled.has(s.node.id)).map((s) => s.node.label || s.node.id);
  const whatIf = names.length === 0 ? null
    : verdict === claim.verdict
      ? `If ${list(names)} ${fell(names)}, this claim would still be ${VERDICT_LABEL[verdict].toLowerCase()}.`
      : `If ${list(names)} ${fell(names)}, this claim would go from ${VERDICT_LABEL[claim.verdict].toLowerCase()} to ${VERDICT_LABEL[verdict].toLowerCase()}.`;
  return {
    claim: { id: claim.id, label: claim.text, state: top.state, score: top.score, pulled: false, verdict },
    sources: sources.map((s) => ({
      id: s.node.id, label: s.node.label || s.node.id, state: res[s.node.id].state, score: res[s.node.id].score,
      pulled: pulled.has(s.node.id), origin: s.origin, role: s.edge.role,
    })),
    whatIf,
  };
}

const fell = (names: string[]) => (names.length === 1 ? "fell" : "all fell");

function list(names: string[]): string {
  return names.length <= 1 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
}


/**
 * Render the tower into `host` (replacing its contents). `onToggle(id)` pulls or restores a
 * source; the caller updates its pulled set and calls this again. `previous` is the claim's
 * state before this render, so a change can animate (wobble or fall).
 */
export function renderTower(
  host: HTMLElement, claim: ClaimResult, pulled: ReadonlySet<string>, onToggle: (id: string) => void,
  previous?: State,
): TowerView {
  const doc = host.ownerDocument;
  const view = towerView(claim, pulled);
  const div = (cls: string, text?: string) => {
    const d = doc.createElement("div");
    d.className = cls;
    if (text !== undefined) d.textContent = text;
    return d;
  };

  const top = div(`block claim-block state-${view.claim.state}`);
  if (previous && previous !== view.claim.state) {
    top.classList.add(view.claim.state === "fallen" ? "falling" : "wobble");
  }
  top.append(div("block-label", "This claim"), div("block-score", pct(view.claim.score)));
  top.title = `This claim: ${VERDICT_LABEL[view.claim.verdict].toLowerCase()} (${pct(view.claim.score)})`;

  const row = div("source-row");
  for (const s of view.sources) {
    const b = doc.createElement("button");
    b.type = "button";
    b.className = `block source-block state-${s.state}${s.pulled ? " pulled" : ""} role-${s.role}`;
    b.dataset.sourceId = s.id;
    b.setAttribute("aria-pressed", String(s.pulled));
    b.title = `${s.pulled ? "Put back" : "Pull out"} ${s.label} (${s.role === "central" ? "the claim rests on it" : "background evidence"})`;
    b.append(div("block-label", s.label), div("block-score", s.pulled ? "pulled" : pct(s.score)));
    b.addEventListener("click", () => onToggle(s.id));
    row.append(b);
  }

  // The tower stands on a base slab; the what-if line sits under it, outside the stage.
  const stage = div("tower");
  stage.append(top);
  if (view.sources.length > 0) stage.append(row);
  else stage.append(div("tower-empty", "No sources to pull."));
  const base = div("tower-base");
  base.setAttribute("aria-hidden", "true");
  stage.append(base);
  const changed = view.whatIf !== null && view.claim.verdict !== claim.verdict;
  const whatIf = div(`what-if${changed ? " changed" : ""}`,
    view.whatIf ?? (view.sources.length > 0 ? "Pull out a source to see what happens if it fails." : ""));
  whatIf.setAttribute("aria-live", "polite");
  host.replaceChildren(stage, whatIf);
  return view;
}
