import { readdir, readFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";

import { describe, expect, it } from "vitest";

// @ts-expect-error - plain JS build script
import { build } from "../build.mjs";

describe("build", () => {
  it("produces a loadable extension with no eval anywhere", async () => {
    const out = await build({ outdir: path.join(os.tmpdir(), `topple-ext-${process.pid}`) });
    const files = await readdir(out);
    for (const f of ["manifest.json", "background.js", "content.js", "sidepanel.js", "options.js", "sidepanel.html", "options.html", "panel.css"]) {
      expect(files).toContain(f);
    }
    const manifest = JSON.parse(await readFile(path.join(out, "manifest.json"), "utf8"));
    expect(manifest.manifest_version).toBe(3);
    for (const f of files.filter((f) => f.endsWith(".js"))) {
      const js = await readFile(path.join(out, f), "utf8");
      expect(js, f).not.toMatch(/new Function\s*\(|\beval\s*\(/);
    }
  }, 30_000);
});
