import { describe, expect, it } from "vitest";
import { stripMarkdown } from "../src/markdown";

describe("stripMarkdown", () => {
  it("removes headings, bold, italics, code and list markers but keeps the words", () => {
    const out = stripMarkdown("## **1. Pure water** conducts _poorly_\n\n- Two *hydrogen* atoms\n1. One `O` atom\n> quoted");
    expect(out).toBe("1. Pure water conducts _poorly_\n\nTwo hydrogen atoms\nOne O atom\nquoted");
  });

  it("drops display math and unwraps inline math", () => {
    const out = stripMarkdown("Ions split:\n\n\\\\[ 2H_2O \\rightleftharpoons H_3O^+ + OH^- \\\\]\n\n- \\\\(Na^+\\\\): positive sodium ions");
    expect(out).toBe("Ions split:\n\nNa^+: positive sodium ions");
  });

  it("drops image links, link-only lines and stray citation numbers; keeps link text inline", () => {
    const out = stripMarkdown("See [the study](https://x.org/a) here.\n\n[Chip title](https://images.example/z?purpose=inline)\n\n6\n\n![fig](https://i/p.png)\nDone.");
    expect(out).toBe("See the study here.\n\nDone.");
  });

  it("turns table rows into short lines and drops the rule row", () => {
    const out = stripMarkdown("| Substance | Conductivity |\n| --- | --- |\n| Tap water | Conducts somewhat |");
    expect(out).toBe("Substance: Conductivity\nTap water: Conducts somewhat");
  });

  it("leaves plain text alone", () => {
    const t = "Aspirin reduced risk by 20% (Smith 2020). It is 3 * 4 = 12.";
    expect(stripMarkdown(t)).toBe(t);
  });
});
