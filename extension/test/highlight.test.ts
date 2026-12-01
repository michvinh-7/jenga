// @vitest-environment jsdom
import { beforeEach, describe, expect, it } from "vitest";

import {
  applyHighlights, clearHighlights, insideEditable, MARK_ATTR, MARK_CLASS, planSegments, textPieces,
  type HighlightClaim,
} from "../src/highlight";

const claim = (id: string, span: [number, number] | null, verdict: HighlightClaim["verdict"] = "supported"): HighlightClaim => ({ id, span, verdict });

describe("planSegments", () => {
  it("splits a span across text pieces", () => {
    expect(planSegments([5, 5, 5], [claim("a", [3, 12])])).toEqual([
      { piece: 0, from: 3, to: 5, claimId: "a", verdict: "supported" },
      { piece: 1, from: 0, to: 5, claimId: "a", verdict: "supported" },
      { piece: 2, from: 0, to: 2, claimId: "a", verdict: "supported" },
    ]);
  });

  it("drops missing and empty spans, clips to the text and to earlier spans", () => {
    const segs = planSegments([10], [claim("a", null), claim("b", [2, 6]), claim("c", [4, 99]), claim("d", [7, 7])]);
    expect(segs.map((s) => [s.claimId, s.from, s.to])).toEqual([["b", 2, 6], ["c", 6, 10]]);
  });
});

function select(container: Element, startNode: Node, startOffset: number, endNode: Node, endOffset: number): Range {
  const r = container.ownerDocument.createRange();
  r.setStart(startNode, startOffset);
  r.setEnd(endNode, endOffset);
  return r;
}

describe("applyHighlights", () => {
  beforeEach(() => {
    document.body.innerHTML = "";
  });

  it("marks each claim on the page, across element boundaries, and clears cleanly", () => {
    document.body.innerHTML = "<p id=p>Intro. <b>AI tutoring</b> improves scores. Studies show gains. Bye.</p>";
    const p = document.getElementById("p")!;
    const range = select(p, p.firstChild!, 0, p.lastChild!, p.lastChild!.textContent!.length);
    const text = range.toString();
    const a = "AI tutoring improves scores.";
    const b = "Studies show gains.";
    const spans = [a, b].map((s) => [text.indexOf(s), text.indexOf(s) + s.length] as [number, number]);

    expect(applyHighlights(range, text, [claim("c1", spans[0]), claim("c2", spans[1], "shaky")])).toBe("applied");
    const marks = [...document.querySelectorAll(`mark.${MARK_CLASS}`)];
    const byClaim = (id: string) => marks.filter((m) => m.getAttribute(MARK_ATTR) === id).map((m) => m.textContent).join("");
    expect(byClaim("c1")).toBe(a);
    expect(byClaim("c2")).toBe(b);
    expect(p.querySelector("b mark")?.textContent).toBe("AI tutoring");  // the page's own markup is kept
    expect(p.textContent).toBe("Intro. AI tutoring improves scores. Studies show gains. Bye.");

    clearHighlights(document);
    expect(document.querySelector("mark")).toBeNull();
    expect(p.innerHTML).toBe("Intro. <b>AI tutoring</b> improves scores. Studies show gains. Bye.");
  });

  it("maps offsets from a selection that starts and ends mid-node", () => {
    document.body.innerHTML = "<p id=p>xxAlpha beta. Gamma.yy</p>";
    const t = document.getElementById("p")!.firstChild as Text;
    const range = select(document.body, t, 2, t, t.length - 2);
    expect(textPieces(range)).toHaveLength(1);
    expect(applyHighlights(range, "Alpha beta. Gamma.", [claim("c1", [12, 18])])).toBe("applied");
    expect(document.querySelector("mark")?.textContent).toBe("Gamma.");
  });

  it("leaves editors alone", () => {
    document.body.innerHTML = "<div contenteditable=true id=e>My draft claim.</div>";
    const t = document.getElementById("e")!.firstChild!;
    const range = select(document.body, t, 0, t, 15);
    expect(insideEditable(range)).toBe(true);
    expect(applyHighlights(range, "My draft claim.", [claim("c1", [0, 15])])).toBe("editable");
    expect(document.querySelector("mark")).toBeNull();
  });

  it("does nothing if the page changed since the check", () => {
    document.body.innerHTML = "<p id=p>Streaming answer.</p>";
    const t = document.getElementById("p")!.firstChild!;
    const range = select(document.body, t, 0, t, 17);
    expect(applyHighlights(range, "Something else.", [claim("c1", [0, 5])])).toBe("changed");
    expect(applyHighlights(range, "Streaming answer.", [claim("c1", null)])).toBe("empty");
    expect(document.querySelector("mark")).toBeNull();
  });
});
