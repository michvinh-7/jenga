// The panel is meant to look like the website: hold its colours and typefaces to the web app's.
import { readFile } from "node:fs/promises";

import { describe, expect, it } from "vitest";

const read = (p: string) => readFile(new URL(p, import.meta.url), "utf8");

function tokens(css: string, selector: string): Record<string, string> {
  const start = css.indexOf(`${selector} {`);
  const body = css.slice(start, css.indexOf("}", start)).replace(/\/\*.*?\*\//gs, "");
  return Object.fromEntries([...body.matchAll(/(--[\w-]+):\s*(#[0-9a-f]{3,8})\s*;/gi)].map((m) => [m[1], m[2].toLowerCase()]));
}

describe("panel theme", () => {
  for (const selector of [":root", ':root[data-theme="light"]']) {
    it(`uses the website's colours (${selector})`, async () => {
      const web = tokens(await read("../../web/app/globals.css"), selector);
      const panel = tokens(await read("../static/panel.css"), selector);
      expect(Object.keys(web).length).toBeGreaterThan(15);
      expect(panel).toMatchObject(web);
    });
  }

  it("uses the website's typefaces", async () => {
    const css = await read("../static/panel.css");
    for (const family of ["Archivo", "Source Serif 4", "JetBrains Mono"]) expect(css).toContain(`font-family: "${family}"`);
    expect(css).not.toMatch(/"Inter"|Instrument Serif/);
  });
});
