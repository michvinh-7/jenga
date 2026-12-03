// Side-panel rendering. Pure DOM (no chrome.* calls) so it can be tested in jsdom.
// Everything shown comes from web pages, LLM output or paper abstracts, so it is set with
// textContent only, never innerHTML.
import type { Edge, GraphNode } from "@topple/core/src/types";

import type { ClaimResult, ClaimVerdict } from "./api";
import { when } from "./history";
import type { LiveState } from "./state";

export const VERDICT_LABEL: Record<ClaimVerdict, string> = {
  supported: "Supported",
  shaky: "Shaky",
  unsupported: "Unsupported",
  unverified: "Couldn't verify",
};

export const VERDICT_HINT: Record<ClaimVerdict, string> = {
  supported: "Its sources back it up.",
  shaky: "The evidence is mixed, weak or only partly matches.",
  unsupported: "A source it relies on fails it (retracted, missing or contradicting).",
  unverified: "No source could confirm or deny it from the abstracts available.",
};

const VERDICTS: ClaimVerdict[] = ["supported", "shaky", "unsupported", "unverified"];

const EDGE_LABEL: Record<string, string> = {
  supported: "Supports the claim",
  partly: "Partly supports it",
  contradicted: "Contradicts it",
  cant_verify: "Doesn't settle it",
};

const STATUS_LABEL: Record<string, string> = {
  corrected: "Corrected after publication",
  concern: "Expression of concern",
  retracted: "Retracted",
  not_found: "Not found in any registry",
  unresolved: "Couldn't look this up",
};

/** Shown under "Couldn't verify": it is not a finding that the claim is wrong. */
export const UNVERIFIED_NOTE =
  "This doesn't mean it's wrong. No abstract Topple could read settles it, which is common for textbook or background facts that papers don't restate.";

export interface SourceView {
  node: GraphNode;
  edge: Edge;
  origin: "named" | "found";
}

/** The sources under a claim: the ones the text named first, then the ones found by search. */
export function sourcesOf(claim: ClaimResult): SourceView[] {
  const byId = new Map(claim.graph.nodes.map((n) => [n.id, n]));
  return claim.graph.edges
    .filter((e) => e.to === claim.id && byId.get(e.from)?.layer === "citation")
    .map((edge) => ({ node: byId.get(edge.from)!, edge, origin: claim.origins[edge.from] ?? "found" }))
    .sort((a, b) => Number(a.origin === "found") - Number(b.origin === "found"));
}

function el<K extends keyof HTMLElementTagNameMap>(
  doc: Document, tag: K, className?: string, text?: string,
): HTMLElementTagNameMap[K] {
  const e = doc.createElement(tag);
  if (className) e.className = className;
  if (text !== undefined) e.textContent = text;
  return e;
}

/** A doi.org link, only for strings shaped like a DOI. */
export function doiHref(doi: string | null | undefined): string | null {
  if (!doi || !/^10\.\d{4,9}\/\S+$/.test(doi)) return null;
  return `https://doi.org/${encodeURI(doi)}`;
}

export function pct(score: number | null | undefined): string {
  return score === null || score === undefined ? "–" : `${Math.round(score * 100)}%`;
}

/** A source as one row that opens to show its quote and the reason for its verdict. */
export function renderSource(doc: Document, s: SourceView, open = false): HTMLElement {
  const verdict = s.edge.verdict ?? "cant_verify";
  const li = el(doc, "li");
  const details = el(doc, "details", `source verdict-edge-${verdict}`);
  details.open = open;
  const summary = el(doc, "summary");
  const dot = el(doc, "span", `dot dot-${verdict}`);
  dot.setAttribute("aria-hidden", "true");
  summary.append(dot, el(doc, "span", "source-name", s.node.label || s.node.doi || s.node.id),
    el(doc, "span", `origin origin-${s.origin}`, s.origin === "named" ? "cited in your text" : "found by Topple"));
  details.append(summary);

  const body = el(doc, "div", "source-body");
  const status = s.node.status && STATUS_LABEL[s.node.status];
  if (status) body.append(el(doc, "p", `status status-${s.node.status}`, status));
  // A missing or retracted source is the story; "doesn't settle it" next to it only confuses.
  const failed = s.node.status === "not_found" || s.node.status === "retracted";
  if (!(failed && verdict === "cant_verify")) body.append(el(doc, "p", "edge-verdict", EDGE_LABEL[verdict]));
  const ev = s.edge.evidence ?? {};
  if (typeof ev.quote === "string" && ev.quote) body.append(el(doc, "blockquote", "quote", ev.quote));
  if (typeof ev.reason === "string" && ev.reason) body.append(el(doc, "p", "reason", ev.reason));
  const href = doiHref(s.node.doi);
  if (href) {
    const a = el(doc, "a", "source-link", "Open the paper");
    a.href = href;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    body.append(a);
  }
  details.append(body);
  li.append(details);
  return li;
}

/** Draws something (the mini tower) into a card; render.ts stays free of the scoring engine. */
export type MountTower = (host: HTMLElement, claim: ClaimResult) => void;

/** One line on the claim's figures, or null when there's nothing worth saying. */
export function numbersNote(claim: ClaimResult): string | null {
  const n = claim.numbers;
  if (!n || n.figures.length === 0) return null;
  const list = (xs: string[]) => xs.map((x) => `“${x}”`).join(", ");
  if (n.status === "unconfirmed") {
    const missing = n.figures.filter((f) => f.found_in.length === 0).map((f) => f.text);
    return `⚠ ${list(missing)} ${missing.length === 1 ? "isn't" : "aren't"} in any abstract that backs this claim. The figure may be invented or misquoted.`;
  }
  if (n.status === "confirmed") {
    const names = new Map(claim.graph.nodes.map((x) => [x.id, x.label || x.id]));
    const where = [...new Set(n.figures.flatMap((f) => f.found_in))].map((id) => names.get(id) ?? id);
    return `${list(n.figures.map((f) => f.text))} ${n.figures.length === 1 ? "appears" : "appear"} in ${where.join(", ")}.`;
  }
  return null;  // no_support: the verdict already says nothing backs it
}

/** Warns when the text's own sources couldn't be looked up and the verdict rests on papers Topple found instead.
    Not an accusation: real books and reports fail lookup too. */
export function citationNote(claim: ClaimResult): string | null {
  const sources = sourcesOf(claim);
  const named = sources.filter((s) => s.origin === "named");
  if (named.length === 0 || named.some((s) => s.node.status !== "unresolved")) return null;
  if (!sources.some((s) => s.origin === "found")) return null;
  const [what, check] = named.length === 1 ? ["source", "that source"] : ["sources", "those sources"];
  return `\u26a0 Topple couldn't look up the ${what} your text cites. The evidence below comes from other papers it found, so check ${check} yourself.`;
}

export function renderClaim(doc: Document, claim: ClaimResult, focused = false, mountTower?: MountTower): HTMLElement {
  const card = el(doc, "article", `claim verdict-${claim.verdict}${focused ? " focused" : ""}`);
  card.id = `claim-${claim.id}`;
  card.dataset.claimId = claim.id;
  card.dataset.verdict = claim.verdict;

  const head = el(doc, "header", "claim-head");
  const badge = el(doc, "span", `badge badge-${claim.verdict}`, VERDICT_LABEL[claim.verdict]);
  badge.title = VERDICT_HINT[claim.verdict];
  const score = el(doc, "span", "claim-score", pct(claim.score));
  score.title = "How well the evidence holds this claim up";
  head.append(badge, score);
  card.append(head, el(doc, "p", "claim-text", claim.text));
  const unlooked = citationNote(claim);
  if (unlooked) {
    const note = el(doc, "p", "citation-note", unlooked);
    note.setAttribute("role", "note");
    card.append(note);
  }
  if (claim.verdict === "unverified") card.append(el(doc, "p", "unverified-note", UNVERIFIED_NOTE));
  if (claim.query) card.append(el(doc, "p", "search-note", `Searched for papers on “${claim.query}”`));
  const figuresNote = numbersNote(claim);
  if (figuresNote) {
    const note = el(doc, "p", `numbers-note numbers-${claim.numbers!.status}`, figuresNote);
    if (claim.numbers!.status === "unconfirmed") note.setAttribute("role", "note");
    card.append(note);
  }
  if (mountTower) {
    const host = el(doc, "div", "tower-host");
    card.append(host);
    mountTower(host, claim);
  }

  const sources = sourcesOf(claim);
  if (sources.length === 0) {
    card.append(el(doc, "p", "empty", "No source is named here, and Topple found no related papers with an abstract to check it against."));
  } else {
    const section = el(doc, "section", "evidence");
    section.append(el(doc, "p", "evidence-title", sources.length === 1 ? "1 source" : `${sources.length} sources`));
    const ul = el(doc, "ul", "sources");
    for (const s of sources) ul.append(renderSource(doc, s, focused));
    section.append(ul);
    card.append(section);
  }
  return card;
}

export const HIGHLIGHT_NOTE: Record<string, string | undefined> = {
  applied: "Claims are highlighted on the page. Click one to jump to its evidence.",
  editable: "No highlights inside editors, so your document isn't changed. The results are all here.",
  changed: "The page changed after the check, so nothing was highlighted.",
};

export function summary(claims: ClaimResult[]): string {
  if (claims.length === 0) return "No checkable claims found in this text.";
  const n = (v: ClaimVerdict) => claims.filter((c) => c.verdict === v).length;
  const parts = VERDICTS.filter((v) => n(v) > 0).map((v) => `${n(v)} ${VERDICT_LABEL[v].toLowerCase()}`);
  return `${claims.length} claim${claims.length === 1 ? "" : "s"}: ${parts.join(", ")}.`;
}

/** The pinned bar at the top: one pill per verdict, each jumping to its first claim. */
function renderTally(doc: Document, claims: ClaimResult[], seconds?: number): HTMLElement {
  const nav = el(doc, "nav", "tally");
  nav.setAttribute("aria-label", summary(claims));
  const count = claims.length === 1 ? "1 claim" : `${claims.length} claims`;
  nav.append(el(doc, "span", "tally-count", seconds === undefined ? count : `${count} in ${seconds.toFixed(1)} s`));
  for (const v of VERDICTS) {
    const n = claims.filter((c) => c.verdict === v).length;
    if (n === 0) continue;
    const pill = el(doc, "button", `tally-pill tally-${v}`);
    pill.type = "button";
    pill.dataset.verdict = v;
    const swatch = el(doc, "span", `swatch swatch-${v}`);
    swatch.setAttribute("aria-hidden", "true");
    pill.append(swatch, doc.createTextNode(`${n} ${VERDICT_LABEL[v].toLowerCase()}`));
    pill.addEventListener("click", () => {
      const first = nav.parentElement?.querySelector<HTMLElement>(`article.claim[data-verdict="${v}"]`);
      first?.scrollIntoView({ behavior: "smooth", block: "start" });
    });
    nav.append(pill);
  }
  return nav;
}

function renderIdle(doc: Document): HTMLElement {
  const box = el(doc, "div", "idle");
  const tower = el(doc, "div", "idle-tower");
  tower.setAttribute("aria-hidden", "true");
  const base = el(doc, "span");
  base.append(el(doc, "i"), el(doc, "i"), el(doc, "i"));
  tower.append(el(doc, "span"), el(doc, "span"), base);
  const how = el(doc, "p");
  const kbd = el(doc, "kbd", undefined, "Ctrl+Shift+Y");
  how.append("Select a paragraph on any page and right-click “Check claims with Topple”, or press ", kbd, ".");
  box.append(tower, el(doc, "h2", undefined, "See what each claim stands on."), how,
    el(doc, "p", undefined, "You can also paste text above, or try a sample to see what a check looks like."));
  return box;
}

function renderChecking(doc: Document, startedAt?: number, now = Date.now()): HTMLElement {
  const box = el(doc, "div", "checking");
  box.setAttribute("role", "status");
  const head = el(doc, "div", "checking-head");
  const elapsed = el(doc, "span", "elapsed", startedAt ? `${Math.max(0, Math.floor((now - startedAt) / 1000))} s` : "");
  if (startedAt) elapsed.dataset.startedAt = String(startedAt);
  head.append(el(doc, "span", undefined, "Checking claims…"), elapsed);
  const steps = el(doc, "ol");
  for (const s of ["Picks out each checkable claim", "Looks up cited papers, or searches for related ones",
    "Reads each abstract for a quote that settles the claim"]) steps.append(el(doc, "li", undefined, s));
  const skeleton = el(doc, "div", "skeleton");
  skeleton.setAttribute("aria-hidden", "true");
  skeleton.append(el(doc, "span"), el(doc, "span"));
  box.append(head, steps, skeleton);
  return box;
}

/** Refresh the "12 s" counter while a check runs, without re-rendering. */
export function tickElapsed(root: HTMLElement, now = Date.now()): void {
  const e = root.querySelector<HTMLElement>(".elapsed[data-started-at]");
  if (e) e.textContent = `${Math.max(0, Math.floor((now - Number(e.dataset.startedAt)) / 1000))} s`;
}

export interface RenderOptions {
  focusedClaim?: string | null;
  mountTower?: MountTower;
  /** Shown as "Try again" on an error with text to retry. */
  onRetry?: (text: string) => void;
  now?: number;
}

export function renderState(root: HTMLElement, state: LiveState, opts: RenderOptions = {}): void {
  const doc = root.ownerDocument;
  root.replaceChildren();
  if (state.status === "idle") {
    root.append(renderIdle(doc));
    return;
  }
  if (state.status === "checking") {
    root.append(renderChecking(doc, state.startedAt, opts.now));
    return;
  }
  if (state.status === "error") {
    const card = el(doc, "div", "error-card");
    card.setAttribute("role", "alert");
    card.append(el(doc, "p", "error", state.message));
    if (opts.onRetry && state.text.trim()) {
      const retry = el(doc, "button", "button quiet", "Try again");
      retry.type = "button";
      retry.addEventListener("click", () => opts.onRetry!(state.text));
      card.append(retry);
    }
    root.append(card);
    return;
  }
  root.append(renderTally(doc, state.result.claims, state.result.usage?.seconds));
  if (state.demo) {
    const banner = el(doc, "p", `notice demo${state.demo.illustrative ? " illustrative" : ""}`,
      state.demo.illustrative
        ? "Sample result, made up to show the layout: the papers and quotes are not real. Check claims runs this text for real."
        : "Sample result: a saved real check, not a live one. Check claims runs it again.");
    banner.title = state.demo.note;
    root.append(banner);
  }
  if (state.saved) {
    root.append(el(doc, "p", "notice saved",
      `Saved check from ${when(state.saved.at)}, not rerun: the evidence may have changed. Check claims runs it again.`));
  }
  const note = state.highlight && HIGHLIGHT_NOTE[state.highlight];
  if (note && state.result.claims.length > 0) root.append(el(doc, "p", "notice highlight-note", note));
  if (state.result.claims.length === 0) {
    root.append(el(doc, "p", "notice", "No checkable claims found in this text. Topple looks for statements of fact: findings, effects, statistics."));
  }
  for (const c of state.result.claims) root.append(renderClaim(doc, c, c.id === opts.focusedClaim, opts.mountTower));
}
