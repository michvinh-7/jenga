import { readFileSync } from "node:fs";
import { join } from "node:path";

export interface EvalMeasure {
  id: string;
  /** Plain-words name of the measure, e.g. "Retractions caught". */
  label: string;
  numerator: number;
  denominator: number;
  /** Errors and outage-dependent items counted as misses, shown beside the headline figure when present. */
  strict?: { numerator: number; denominator: number };
  /** How it was measured, in one sentence. */
  how: string;
}

export interface EvalSummary {
  /** YYYY-MM-DD of the run. */
  date: string;
  measures: EvalMeasure[];
  /** Limits to state wherever the numbers appear. */
  limits: string[];
}

const isObj = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);
const count = (v: unknown): v is number => typeof v === "number" && Number.isInteger(v) && v >= 0;
const text = (v: unknown): v is string => typeof v === "string" && v.trim() !== "";

function fraction(n: unknown, d: unknown): boolean {
  return count(n) && count(d) && d > 0 && n <= d;
}

/**
 * Strict check of the file's shape. Anything wrong (a missing field, a numerator above its denominator, a bad date)
 * returns null, so a bad file shows nothing instead of a wrong number.
 */
export function parseEvalSummary(raw: unknown): EvalSummary | null {
  if (!isObj(raw) || !text(raw.date) || !/^\d{4}-\d{2}-\d{2}$/.test(raw.date)) return null;
  if (!Array.isArray(raw.measures) || raw.measures.length === 0) return null;
  const measures: EvalMeasure[] = [];
  for (const m of raw.measures) {
    if (!isObj(m) || !text(m.id) || !text(m.label) || !text(m.how) || !fraction(m.numerator, m.denominator)) return null;
    let strict: EvalMeasure["strict"];
    if (m.strict !== undefined) {
      if (!isObj(m.strict) || !fraction(m.strict.numerator, m.strict.denominator)) return null;
      strict = { numerator: m.strict.numerator as number, denominator: m.strict.denominator as number };
    }
    measures.push({ id: m.id, label: m.label, numerator: m.numerator as number, denominator: m.denominator as number, strict, how: m.how });
  }
  const limits = raw.limits ?? [];
  if (!Array.isArray(limits) || !limits.every(text)) return null;
  return { date: raw.date, measures, limits: limits as string[] };
}

/** Reads `public/eval-summary.json`. Missing or invalid means null: nothing unmeasured is ever shown. */
export function loadEvalSummary(path: string = join(process.cwd(), "public", "eval-summary.json")): EvalSummary | null {
  try {
    return parseEvalSummary(JSON.parse(readFileSync(path, "utf8")));
  } catch {
    return null;
  }
}

export const percent = (n: number, d: number): string => `${((n / d) * 100).toFixed(1)}%`;
