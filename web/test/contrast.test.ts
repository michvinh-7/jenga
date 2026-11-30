import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, test } from "vitest";
import type { State } from "@topple/core";
import { stateStyle } from "../lib/style";
import { contrastRatio } from "./contrast";

type Tokens = Record<string, string>;

/** Reads the custom properties declared in the first rule whose selector is exactly `selector`. */
function tokens(css: string, selector: string): Tokens {
  const start = css.indexOf(`${selector} {`);
  if (start < 0) throw new Error(`No rule for ${selector}`);
  const body = css.slice(css.indexOf("{", start) + 1, css.indexOf("}", start));
  const out: Tokens = {};
  for (const m of body.matchAll(/--([\w-]+)\s*:\s*(#[0-9a-fA-F]{3,6})/g)) out[m[1]!] = m[2]!;
  return out;
}

const css = readFileSync(join(__dirname, "../app/globals.css"), "utf8");
const dark = tokens(css, ":root");
const light = { ...dark, ...tokens(css, ':root[data-theme="light"]') };
const themes = { dark, light } as const;

test("the parser found the tokens", () => {
  expect(dark["ground"]).toBe("#0b0f17");
  expect(light["ground"]).toBe("#f4f6f9");
});

test("contrastRatio matches known WCAG values", () => {
  expect(contrastRatio("#000000", "#ffffff")).toBeCloseTo(21, 5);
  expect(contrastRatio("#777777", "#777777")).toBeCloseTo(1, 5);
  expect(contrastRatio("#fff", "#000")).toBeCloseTo(21, 5);
});

const STATES: State[] = ["stable", "wobbling", "fallen", "unscored", "unresolved", "floating", "excluded"];

describe.each(["dark", "light"] as const)("%s theme", (theme) => {
  const t = themes[theme];

  test("block fills and stripes keep 4.5:1 against ink text", () => {
    for (const state of STATES) {
      for (const kind of [undefined, "own_data" as const]) {
        const s = stateStyle(state, kind, theme);
        for (const bg of [s.fill, s.stripe].filter((c): c is string => !!c)) {
          expect(contrastRatio(bg, t["block-ink"]!), `${state}/${kind} ${bg}`).toBeGreaterThanOrEqual(4.5);
        }
      }
    }
  });

  test("style fills agree with the block tokens", () => {
    expect(stateStyle("stable", undefined, theme).fill).toBe(t["block-holds"]);
    expect(stateStyle("wobbling", undefined, theme).fill).toBe(t["block-wobbling"]);
    expect(stateStyle("fallen", undefined, theme).fill).toBe(t["block-fallen"]);
    expect(stateStyle("unscored", undefined, theme).fill).toBe(t["block-unscored"]);
    expect(stateStyle("unscored", undefined, theme).stripe).toBe(t["block-unscored-stripe"]);
    expect(stateStyle("stable", "own_data", theme).fill).toBe(t["block-own"]);
  });

  test("text colours pass 4.5:1 on ground and panel", () => {
    for (const name of ["text", "muted", "accent", "danger", "ok", "warn"]) {
      for (const surface of ["ground", "panel"]) {
        expect(contrastRatio(t[name]!, t[surface]!), `${name} on ${surface}`).toBeGreaterThanOrEqual(4.5);
      }
    }
  });
});
