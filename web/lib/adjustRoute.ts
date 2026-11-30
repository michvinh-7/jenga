import { GraphError, validateGraph, type Graph } from "@topple/core";
import {
  ADJUST_DAILY_LIMIT,
  AdjustError,
  AdjustLimiter,
  buildAdjustRequest,
  INSTRUCTION_MAX,
  PAPER_ID_MAX,
  parseAdjustResponse,
} from "./adjust";

/** At least twice a 60-reference paper plus a full instruction (about 30 KB). */
export const ADJUST_MAX_BODY = 128 * 1024;
export const ADJUST_TIMEOUT_MS = 60_000;
const json = (status: number, body: unknown) => Response.json(body, { status });

/** Used only to key rate limits; never trusted for anything else. */
export function clientIp(req: Request): string {
  const forwarded = req.headers.get("x-forwarded-for")?.split(",")[0]?.trim();
  if (forwarded) return forwarded;
  const real = req.headers.get("x-real-ip")?.trim();
  return real || "unknown";
}

export function dailyLimitFrom(env: Record<string, string | undefined>): number {
  const raw = env.ADJUST_DAILY_LIMIT?.trim();
  if (!raw || !/^\d+$/.test(raw)) return ADJUST_DAILY_LIMIT;
  return Number(raw);
}

/** Read the body as text, counting bytes as they arrive; null once it passes `max` (the stream is cancelled). */
async function readCapped(req: Request, max: number): Promise<string | null> {
  if (!req.body) return "";
  const reader = req.body.getReader();
  const chunks: Uint8Array[] = [];
  let size = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > max) {
      await reader.cancel().catch(() => {});
      return null;
    }
    chunks.push(value);
  }
  const all = new Uint8Array(size);
  let at = 0;
  for (const c of chunks) {
    all.set(c, at);
    at += c.byteLength;
  }
  return new TextDecoder().decode(all);
}

const isAbort = (e: unknown) => e instanceof Error && (e.name === "AbortError" || e.name === "TimeoutError");

export function createAdjustHandler({
  fetch: doFetch = globalThis.fetch,
  env = process.env as Record<string, string | undefined>,
  limiter = new AdjustLimiter({ daily: dailyLimitFrom(env) }),
  timeoutMs = ADJUST_TIMEOUT_MS,
}: {
  fetch?: typeof globalThis.fetch;
  env?: Record<string, string | undefined>;
  limiter?: AdjustLimiter;
  timeoutMs?: number;
} = {}): (req: Request) => Promise<Response> {
  return async (req) => {
    const key = env.ANTHROPIC_API_KEY;
    if (!key) return json(503, { error: "Adjust is not configured" });

    const tooLarge = json(400, { error: "Request too large" });
    if (Number(req.headers.get("content-length") ?? 0) > ADJUST_MAX_BODY) return tooLarge;
    const text = await readCapped(req, ADJUST_MAX_BODY);
    if (text === null) return tooLarge;

    let body: unknown;
    try {
      body = JSON.parse(text);
    } catch {
      return json(400, { error: "Request body is not valid JSON" });
    }
    const b = body as { paperId?: unknown; graph?: unknown; instruction?: unknown } | null;
    if (!b || typeof b.paperId !== "string" || typeof b.instruction !== "string" || typeof b.graph !== "object" || !b.graph) {
      return json(400, { error: "Expected { paperId, graph, instruction }" });
    }
    if (b.paperId.length < 1 || b.paperId.length > PAPER_ID_MAX) {
      return json(400, { error: `paperId must be 1 to ${PAPER_ID_MAX} characters` });
    }
    const instruction = b.instruction.trim();
    if (!instruction) return json(400, { error: "Instruction is empty" });
    if (instruction.length > INSTRUCTION_MAX) {
      return json(400, { error: `Instruction is longer than ${INSTRUCTION_MAX} characters` });
    }
    const graph = b.graph as Graph;
    try {
      validateGraph(graph);
    } catch (e) {
      if (e instanceof GraphError) return json(400, { error: `Invalid graph: ${e.message}` });
      throw e;
    }
    const refused = limiter.take(clientIp(req), b.paperId);
    if (refused) return json(429, { error: refused });

    // Logs carry only the status, the upstream request-id and error type: never the key, headers or bodies.
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    try {
      let upstream: Response;
      try {
        upstream = await doFetch("https://api.anthropic.com/v1/messages", {
          method: "POST",
          headers: {
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
            "anthropic-beta": "server-side-fallback-2026-07-01",
            "content-type": "application/json",
          },
          body: JSON.stringify(buildAdjustRequest(graph, instruction)),
          signal: controller.signal,
        });
      } catch (e) {
        if (controller.signal.aborted || isAbort(e)) {
          console.error(`/api/adjust: Claude timed out after ${timeoutMs} ms`);
          return json(504, { error: "Claude took too long" });
        }
        console.error(`/api/adjust: Claude request failed (${e instanceof Error ? e.name : typeof e})`);
        return json(502, { error: "Claude request failed" });
      }
      if (!upstream.ok) {
        console.error(
          `/api/adjust: Claude returned ${upstream.status} (request-id ${upstream.headers.get("request-id") ?? "none"})`,
        );
        return json(502, { error: `Claude request failed (${upstream.status})` });
      }

      try {
        return json(200, parseAdjustResponse(graph, await upstream.json()));
      } catch (e) {
        if (e instanceof AdjustError) return json(422, { error: e.message });
        if (controller.signal.aborted || isAbort(e)) {
          console.error(`/api/adjust: Claude timed out after ${timeoutMs} ms`);
          return json(504, { error: "Claude took too long" });
        }
        if (e instanceof SyntaxError) {
          console.error(`/api/adjust: Claude returned an invalid response (request-id ${upstream.headers.get("request-id") ?? "none"})`);
          return json(502, { error: "Claude request failed (invalid response)" });
        }
        throw e;
      }
    } finally {
      clearTimeout(timer);
    }
  };
}
