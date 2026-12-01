// The pipeline's POST /claims/check endpoint (pipeline/README.md, "Claim checks for short text").
import type { Graph, State } from "@topple/core/src/types";

export type ClaimVerdict = "supported" | "shaky" | "unsupported" | "unverified";
export type Origin = "named" | "found";

export interface ClaimResult {
  id: string;
  text: string;
  /** [start, end) of the claim in the text that was sent, or null if the model reworded it. */
  span: [number, number] | null;
  verdict: ClaimVerdict;
  state: State;
  score: number | null;
  /** Source node id -> whether the text named it or the server found it by search. */
  origins: Record<string, Origin>;
  /** The keywords Topple searched for papers with, when it searched. */
  query?: string | null;
  /** Are the claim's figures (45%, 3-fold, 1,200) in the abstracts that back it? */
  numbers?: NumbersCheck;
  graph: Graph;
}

export interface NumbersCheck {
  status: "no_figures" | "no_support" | "confirmed" | "unconfirmed";
  figures: { text: string; found_in: string[] }[];
}

export interface Usage {
  seconds: number;
  cost_usd: number;
}

export interface CheckResponse {
  claims: ClaimResult[];
  usage?: Usage;
}

export type Theme = "dark" | "light" | "system";

export interface Settings {
  apiUrl: string;
  provider: "" | "anthropic" | "gemini";
  apiKey: string;
  theme: Theme;
}

export const MAX_TEXT_CHARS = 5000;
const VERDICTS: ClaimVerdict[] = ["supported", "shaky", "unsupported", "unverified"];

export class CheckError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "CheckError";
  }
}

export function requestHeaders(s: Settings): Record<string, string> {
  const h: Record<string, string> = { "content-type": "application/json" };
  if (s.provider && s.apiKey.trim()) {
    h["X-Topple-Provider"] = s.provider;
    h["X-Topple-Key"] = s.apiKey.trim();
  }
  return h;
}

const NUMBER_STATUSES = ["no_figures", "no_support", "confirmed", "unconfirmed"];

function isNumbers(n: unknown): boolean {
  if (n === undefined) return true;
  const o = n as { status?: unknown; figures?: unknown } | null;
  return !!o && NUMBER_STATUSES.includes(o.status as string) && Array.isArray(o.figures)
    && o.figures.every((f: { text?: unknown; found_in?: unknown }) =>
      typeof f?.text === "string" && Array.isArray(f.found_in) && f.found_in.every((x) => typeof x === "string"));
}

function isClaim(c: unknown): c is ClaimResult {
  if (typeof c !== "object" || c === null) return false;
  const o = c as Record<string, unknown>;
  const span = o.span;
  const spanOk = span === null || (Array.isArray(span) && span.length === 2 && span.every((n) => Number.isInteger(n)));
  const graph = o.graph as Record<string, unknown> | null;
  return typeof o.id === "string" && typeof o.text === "string" && spanOk
    && VERDICTS.includes(o.verdict as ClaimVerdict) && typeof o.state === "string"
    && (o.score === null || typeof o.score === "number")
    && (o.query === undefined || o.query === null || typeof o.query === "string")
    && isNumbers(o.numbers)
    && typeof o.origins === "object" && o.origins !== null
    && typeof graph === "object" && graph !== null && Array.isArray(graph.nodes) && Array.isArray(graph.edges);
}

export function parseResponse(body: unknown): CheckResponse {
  const claims = (body as { claims?: unknown } | null)?.claims;
  if (!Array.isArray(claims) || !claims.every(isClaim)) {
    throw new CheckError("The Topple server sent a reply this extension can't read");
  }
  const u = (body as { usage?: Partial<Usage> }).usage;
  const usage = u && typeof u.seconds === "number" && typeof u.cost_usd === "number" ? { seconds: u.seconds, cost_usd: u.cost_usd } : undefined;
  return usage ? { claims, usage } : { claims };
}

export async function checkClaims(
  settings: Settings, text: string, fetchImpl: typeof fetch = fetch, signal?: AbortSignal,
): Promise<CheckResponse> {
  // Sent exactly as given (not trimmed): the spans in the answer index into this string.
  if (!text.trim()) throw new CheckError("Select or paste some text to check");
  if (text.length > MAX_TEXT_CHARS) {
    throw new CheckError(`That's ${text.length.toLocaleString("en-US")} characters; check at most ${MAX_TEXT_CHARS.toLocaleString("en-US")} at a time`);
  }
  let resp: Response;
  try {
    resp = await fetchImpl(`${settings.apiUrl}/claims/check`, {
      method: "POST", headers: requestHeaders(settings), body: JSON.stringify({ text }), signal,
    });
  } catch (e) {
    if ((e as Error)?.name === "AbortError") throw e;
    throw new CheckError(`Couldn't reach the Topple server at ${settings.apiUrl}. Start it with topple serve, or change the address in Settings.`);
  }
  let body: unknown = null;
  try {
    body = await resp.json();
  } catch {
    // fall through: handled below
  }
  if (!resp.ok) {
    const detail = (body as { detail?: unknown } | null)?.detail;
    throw new CheckError(typeof detail === "string" ? detail : `The Topple server answered ${resp.status}`);
  }
  return parseResponse(body);
}
