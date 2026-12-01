// Inline highlights: wrap each claim's text on the page in a <mark>, coloured by verdict.
//
// The API's spans index into the selected text exactly as Range.toString() returned it, which is
// the concatenation of the selected parts of the Text nodes in document order. So a span maps
// back onto those Text nodes by walking them and counting characters.
import type { ClaimVerdict } from "./api";

export interface HighlightClaim {
  id: string;
  span: [number, number] | null;
  verdict: ClaimVerdict;
}

export interface Segment {
  piece: number;  // index of the text piece
  from: number;   // offsets inside that piece
  to: number;
  claimId: string;
  verdict: ClaimVerdict;
}

export const MARK_CLASS = "topple-live-mark";
export const MARK_ATTR = "data-topple-claim";

// The tower's block colours (web/app/globals.css), as a wash with a solid underline.
const COLOURS: Record<ClaimVerdict, [string, string]> = {
  supported: ["rgba(79, 174, 123, 0.18)", "#4fae7b"],
  shaky: ["rgba(224, 176, 35, 0.22)", "#e0b023"],
  unsupported: ["rgba(229, 89, 79, 0.18)", "#e5594f"],
  unverified: ["rgba(163, 172, 188, 0.20)", "#8b95a8"],
};

const LABEL: Record<ClaimVerdict, string> = {
  supported: "Supported",
  shaky: "Shaky evidence",
  unsupported: "Unsupported",
  unverified: "Couldn't verify",
};

/**
 * Split claim spans over consecutive text pieces of the given lengths. Spans are clipped to the
 * text and to each other (a later overlapping span keeps only its new part); empty ones are dropped.
 */
export function planSegments(lengths: number[], claims: HighlightClaim[]): Segment[] {
  const total = lengths.reduce((a, b) => a + b, 0);
  const spans = claims
    .filter((c): c is HighlightClaim & { span: [number, number] } => c.span !== null)
    .map((c) => ({ ...c, start: Math.max(0, c.span[0]), end: Math.min(total, c.span[1]) }))
    .filter((c) => c.end > c.start)
    .sort((a, b) => a.start - b.start || a.end - b.end);
  const out: Segment[] = [];
  let covered = 0;
  for (const s of spans) {
    const start = Math.max(s.start, covered);
    if (start >= s.end) continue;
    covered = s.end;
    let offset = 0;
    lengths.forEach((len, piece) => {
      const from = Math.max(start, offset) - offset;
      const to = Math.min(s.end, offset + len) - offset;
      if (to > from) out.push({ piece, from, to, claimId: s.id, verdict: s.verdict });
      offset += len;
    });
  }
  return out;
}

interface Piece {
  node: Text;
  start: number;  // selected part of node.data
  end: number;
}

/** The selected part of every Text node in the range, in document order. */
export function textPieces(range: Range): Piece[] {
  const doc = range.startContainer.ownerDocument ?? (range.startContainer as Document);
  const root = range.commonAncestorContainer;
  const pieces: Piece[] = [];
  const add = (node: Text) => {
    const start = node === range.startContainer ? range.startOffset : 0;
    const end = node === range.endContainer ? range.endOffset : node.data.length;
    if (end > start) pieces.push({ node, start, end });
  };
  if (root.nodeType === Node.TEXT_NODE) {
    add(root as Text);
    return pieces;
  }
  const walker = doc.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode: (n) => (range.intersectsNode(n) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT),
  });
  for (let n = walker.nextNode(); n; n = walker.nextNode()) add(n as Text);
  return pieces;
}

/** True when highlighting would edit what the user is writing (inputs, contenteditable editors). */
export function insideEditable(range: Range): boolean {
  const el = (n: Node | null): Element | null => (n?.nodeType === Node.ELEMENT_NODE ? (n as Element) : n?.parentElement ?? null);
  const check = (e: Element | null) => !!e?.closest('[contenteditable=""],[contenteditable="true"],[contenteditable="plaintext-only"],textarea,input');
  return check(el(range.startContainer)) || check(el(range.endContainer)) || check(el(range.commonAncestorContainer));
}

function styleMark(mark: HTMLElement, verdict: ClaimVerdict): void {
  const [bg, line] = COLOURS[verdict];
  // Inline styles: no stylesheet to clash with the page's own CSS.
  mark.style.cssText = `background:${bg};color:inherit;border-bottom:2px solid ${line};border-radius:2px;padding:0;cursor:pointer;`;
}

/** Remove every highlight this extension added, restoring the page's text nodes. */
export function clearHighlights(doc: Document): void {
  for (const mark of [...doc.querySelectorAll<HTMLElement>(`mark.${MARK_CLASS}`)]) {
    const parent = mark.parentNode;
    if (!parent) continue;
    mark.replaceWith(...mark.childNodes);
    parent.normalize();
  }
}

export type HighlightOutcome = "applied" | "editable" | "changed" | "empty";

/**
 * Highlight the claims inside `range`, whose text must still equal `expected` (the text that was
 * checked); otherwise the page changed since and nothing is touched.
 */
export function applyHighlights(range: Range, expected: string, claims: HighlightClaim[]): HighlightOutcome {
  if (insideEditable(range)) return "editable";
  if (range.toString() !== expected) return "changed";
  const pieces = textPieces(range);
  const segments = planSegments(pieces.map((p) => p.end - p.start), claims);
  if (segments.length === 0) return "empty";
  const doc = range.startContainer.ownerDocument!;
  // Right to left within each node, so earlier offsets stay valid while splitting.
  const ordered = [...segments].sort((a, b) => a.piece - b.piece || b.from - a.from);
  for (const s of ordered) {
    const p = pieces[s.piece];
    const target = p.node.splitText(p.start + s.from);
    target.splitText(s.to - s.from);
    const mark = doc.createElement("mark");
    mark.className = MARK_CLASS;
    mark.setAttribute(MARK_ATTR, s.claimId);
    mark.title = `Topple: ${LABEL[s.verdict]}. Click for the evidence.`;
    styleMark(mark, s.verdict);
    target.replaceWith(mark);
    mark.append(target);
  }
  return "applied";
}
