// The built extension must score a tower where eval is forbidden, as in Chrome extension pages.
import { mkdtemp, readFile, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import vm from "node:vm";

import { describe, expect, it } from "vitest";

// @ts-expect-error - plain JS build script
import { bundle } from "../build.mjs";
import { RESPONSE } from "./fixtures";

describe("precompiled schema", () => {
  it("validates and scores a pull with code generation disabled", async () => {
    const dir = await mkdtemp(path.join(os.tmpdir(), "topple-noeval-"));
    const entry = path.join(dir, "entry.ts");
    const towerPath = path.resolve(__dirname, "../src/tower.ts").replaceAll("\\", "/");
    await writeFile(entry, `
      import { towerView } from "${towerPath}";
      const claims = ${JSON.stringify(RESPONSE.claims)};
      let bad = "";
      const bogus = claims[0].graph.nodes.map((n) => (n.layer === "citation" ? { ...n, status: "bogus" } : n));
      try { towerView({ ...claims[0], graph: { ...claims[0].graph, nodes: bogus } }, new Set()); } catch (e) { bad = String(e.message); }
      globalThis.out = { fallen: towerView(claims[0], new Set(["c1n1"])).claim.state, bad };
    `);
    const js = await readFile(await bundle(entry, path.join(dir, "out.js")), "utf8");
    const ctx = vm.createContext({ structuredClone }, { codeGeneration: { strings: false, wasm: false } });
    expect(() => vm.runInContext("new Function('return 1')", ctx)).toThrow();  // the sandbox really forbids it
    vm.runInContext(js, ctx);
    const out = (ctx as { out: { fallen: string; bad: string } }).out;
    expect(out.fallen).toBe("fallen");
    expect(out.bad).toMatch(/invalid graph/);  // the schema check still runs, without eval
  }, 30_000);
});
