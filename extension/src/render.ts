// Side-panel rendering. Pure DOM (no chrome.* calls) so it can be tested in jsdom.
// Everything shown comes from web pages, LLM output or paper abstracts, so it is set with
// textContent only, never innerHTML.
import type { Edge, GraphNode } from "@topple/core/src/types";

import type { ClaimResult, ClaimVerdict } from "./api";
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

const EDGE_LABEL: Record<string, string> = {
  supported: "Supports the claim",
  partly: "Partly supports it",
  contradicted: "Contradicts it",
  cant_verify: "Doesn't settle it",
};

const STATUS_LABEL: Record<string, string> = {
  corrected: "Corrected",
  concern: "Expression of concern",
  retracted: "Retracted",
  not_found: "Not found in any registry",
  unresolved: "Couldn't look this up",
};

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

export function renderSource(doc: Document, s: SourceView): HTMLElement {
  const li = el(doc, "li", `source verdict-edge-${s.edge.verdict ?? "cant_verify"}`);
  const head = el(doc, "div", "source-head");
  const href = doiHref(s.node.doi);
  const name = href ? el(doc, "a", "source-name", s.node.label || s.node.doi || s.node.id) : el(doc, "span", "source-name", s.node.label || s.node.id);
  if (href && name instanceof HTMLAnchorElement) {
    name.href = href;
    name.target = "_blank";
    name.rel = "noopener noreferrer";
  }
  head.append(name, el(doc, "span", `origin origin-${s.origin}`, s.origin === "named" ? "Cited in your text" : "Found by Topple"));
  li.append(head);
  const status = s.node.status && STATUS_LABEL[s.node.status];
  if (status) li.append(el(doc, "div", `status status-${s.node.status}`, status));
  // A missing or retracted source is the story; "doesn't settle it" next to it only confuses.
  const failed = s.node.status === "not_found" || s.node.status === "retracted";
  if (!(failed && (s.edge.verdict ?? "cant_verify") === "cant_verify")) {
    li.append(el(doc, "div", "edge-verdict", EDGE_LABEL[s.edge.verdict ?? "cant_verify"]));
  }
  const ev = s.edge.evidence ?? {};
  if (typeof ev.quote === "string" && ev.quote) li.append(el(doc, "blockquote", "quote", ev.quote));
  if (typeof ev.reason === "string" && ev.reason) li.append(el(doc, "p", "reason", ev.reason));
  return li;
}

/** Draws something (the mini tower) into a card; render.ts stays free of the scoring engine. */
export type MountTower = (host: HTMLElement, claim: ClaimResult) => void;

/** One line on the claim's figures, or null when there's nothing worth saying. */
export function numbersNote(claim: ClaimResult): string | null {
  const n = claim.numbers;
  if (!n || n.figures.length === 0) return null;
  const list = (xs: string[]) => xs.map((x) => `\u201c${x}\u201d`).join(", ");
  if (n.status === "unconfirmed") {
    const missing = n.figures.filter((f) => f.found_in.length === 0).map((f) => f.text);
    return `\u26a0 ${list(missing)} ${missing.length === 1 ? "isn't" : "aren't"} in any abstract that backs this claim. The figure may be invented or misquoted.`;
  }
  if (n.status === "confirmed") {
    const names = new Map(claim.graph.nodes.map((x) => [x.id, x.label || x.id]));
    const where = [...new Set(n.figures.flatMap((f) => f.found_in))].map((id) => names.get(id) ?? id);
    return `${list(n.figures.map((f) => f.text))} ${n.figures.length === 1 ? "appears" : "appear"} in ${where.join(", ")}.`;
  }
  return null;  // no_support: the verdict already says nothing backs it
}

export function renderClaim(doc: Document, claim: ClaimResult, focused = false, mountTower?: MountTower): HTMLElement {
  const card = el(doc, "article", `claim verdict-${claim.verdict}${focused ? " focused" : ""}`);
  card.id = `claim-${claim.id}`;
  card.dataset.claimId = claim.id;
  const head = el(doc, "header", "claim-head");
  const badge = el(doc, "span", `badge badge-${claim.verdict}`, VERDICT_LABEL[claim.verdict]);
  badge.title = VERDICT_HINT[claim.verdict];
  head.append(badge);
  card.append(head, el(doc, "p", "claim-text", claim.text));
  if (claim.query) card.append(el(doc, "p", "search-note", `Topple searched for papers on \u201c${claim.query}\u201d`));
  const figuresNote = numbersNote(claim);
  if (figuresNote) card.append(el(doc, "p", `numbers-note numbers-${claim.numbers!.status}`, figuresNote));
  if (mountTower) {
    const host = el(doc, "div", "tower-host");
    card.append(host);
    mountTower(host, claim);
  }
  const sources = sourcesOf(claim);
  if (sources.length === 0) {
    card.append(el(doc, "p", "empty", "No source is named here, and Topple found no related papers with an abstract to check it against."));
  } else {
    const ul = el(doc, "ul", "sources");
    for (const s of sources) ul.append(renderSource(doc, s));
    card.append(ul);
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
  const parts = (["supported", "shaky", "unsupported", "unverified"] as ClaimVerdict[])
    .filter((v) => n(v) > 0).map((v) => `${n(v)} ${VERDICT_LABEL[v].toLowerCase()}`);
  return `${claims.length} claim${claims.length === 1 ? "" : "s"}: ${parts.join(", ")}.`;
}

export function renderState(
  root: HTMLElement, state: LiveState, focusedClaim: string | null = null, mountTower?: MountTower,
): void {
  const doc = root.ownerDocument;
  root.replaceChildren();
  if (state.status === "idle") {
    root.append(el(doc, "p", "hint", "Select text on any page, right-click and choose “Check claims with Topple”. Or paste text above."));
    return;
  }
  if (state.status === "checking") {
    root.append(el(doc, "p", "status-line checking", "Checking claims against published papers…"));
    return;
  }
  if (state.status === "error") {
    root.append(el(doc, "p", "status-line error", state.message));
    return;
  }
  if (state.demo) {
    const banner = el(doc, "p", `demo-banner${state.demo.illustrative ? " illustrative" : ""}`,
      state.demo.illustrative
        ? "Sample result, made up to show the layout: the papers and quotes are not real. Click Check claims to check this text for real."
        : "Sample result: a saved real check, not a live one. Click Check claims to run it again.");
    banner.title = state.demo.note;
    root.append(banner);
  }
  const usage = state.result.usage;
  root.append(el(doc, "p", "status-line done", summary(state.result.claims) + (usage ? ` Checked in ${usage.seconds.toFixed(1)} s.` : "")));
  const note = state.highlight && HIGHLIGHT_NOTE[state.highlight];
  if (note && state.result.claims.length > 0) root.append(el(doc, "p", "highlight-note", note));
  for (const c of state.result.claims) root.append(renderClaim(doc, c, c.id === focusedClaim, mountTower));
}
