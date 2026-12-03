// Builds the extension into dist/ (load it in chrome://extensions with "Load unpacked").
//
// Chrome extensions forbid eval, but @topple/core compiles the graph JSON Schema with ajv at load
// time, which uses `new Function`. So this build precompiles that one schema check with ajv's
// standalone mode and swaps it into core-ts/src/validate.ts while bundling. The extension keeps the
// exact scoring and validation the web tower uses, and core-ts itself is not changed.
import { cp, mkdir, readFile, rm } from "node:fs/promises";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

import Ajv2020 from "ajv/dist/2020.js";
import standaloneCode from "ajv/dist/standalone/index.js";
import * as esbuild from "esbuild";

const here = path.dirname(fileURLToPath(import.meta.url));
const dist = path.join(here, "dist");
const VIRTUAL = "topple:precompiled-graph-schema";

// The web app's three families (next/font there), bundled so the panel never calls a font CDN.
// All SIL Open Font License 1.1.
const FONTS = [
  ["@fontsource-variable/archivo/files/archivo-latin-wdth-normal.woff2", "archivo.woff2"],
  ["@fontsource/jetbrains-mono/files/jetbrains-mono-latin-500-normal.woff2", "jetbrains-mono.woff2"],
  ["@fontsource-variable/source-serif-4/files/source-serif-4-latin-wght-normal.woff2", "source-serif.woff2"],
  ["@fontsource-variable/source-serif-4/files/source-serif-4-latin-wght-italic.woff2", "source-serif-italic.woff2"],
];

const AJV_IMPORT = 'import Ajv2020, { type AnySchema } from "ajv/dist/2020";';
const AJV_COMPILE = /const checkSchema = new Ajv2020\([^;]*\)\.compile<Graph>\(schema as AnySchema\);/;

async function precompiledSchema() {
  const schema = JSON.parse(await readFile(path.join(here, "..", "contract", "graph.schema.json"), "utf8"));
  // Same options as core-ts/src/validate.ts, plus code generation.
  const ajv = new Ajv2020({ strict: false, allErrors: false, code: { source: true, esm: true } });
  return standaloneCode(ajv, ajv.compile(schema));
}

const noEvalSchema = {
  name: "topple-no-eval-schema",
  setup(build) {
    build.onLoad({ filter: /core-ts[\\/]src[\\/]validate\.ts$/ }, async (args) => {
      const src = await readFile(args.path, "utf8");
      if (!src.includes(AJV_IMPORT) || !AJV_COMPILE.test(src)) {
        throw new Error("core-ts/src/validate.ts changed shape; update build.mjs so the schema stays precompiled");
      }
      const contents = src.replace(AJV_IMPORT, `import checkSchema from "${VIRTUAL}";`).replace(AJV_COMPILE, "");
      return { contents, loader: "ts", resolveDir: path.dirname(args.path) };
    });
    build.onResolve({ filter: new RegExp(`^${VIRTUAL}$`) }, () => ({ path: VIRTUAL, namespace: "topple" }));
    build.onLoad({ filter: /.*/, namespace: "topple" }, async () => ({
      contents: await precompiledSchema(), loader: "js", resolveDir: here,
    }));
  },
};

/** Bundle one extra entry with the same no-eval setup (used by tests). */
export async function bundle(entry, outfile) {
  await esbuild.build({
    entryPoints: [entry], outfile, bundle: true, format: "iife", platform: "neutral", target: "es2022",
    logLevel: "warning", plugins: [noEvalSchema],
  });
  return outfile;
}

export async function build({ outdir = dist, minify = false } = {}) {
  await rm(outdir, { recursive: true, force: true });
  await mkdir(outdir, { recursive: true });
  await esbuild.build({
    entryPoints: ["background", "content", "sidepanel", "options"].map((n) => path.join(here, "src", `${n}.ts`)),
    outdir, bundle: true, format: "iife", target: "chrome116", minify, sourcemap: false,
    logLevel: "warning", plugins: [noEvalSchema],
  });
  await cp(path.join(here, "static"), outdir, { recursive: true });
  await mkdir(path.join(outdir, "fonts"), { recursive: true });
  const require = createRequire(import.meta.url);
  for (const [from, to] of FONTS) await cp(require.resolve(from), path.join(outdir, "fonts", to));
  return outdir;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const out = await build({ minify: process.argv.includes("--minify") });
  console.log(`Built the extension into ${path.relative(process.cwd(), out) || "."}`);
}
