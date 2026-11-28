import { GraphError, validateGraph, type Graph } from "@jenga/core";
import { AdjustError, AdjustLimiter, buildAdjustRequest, INSTRUCTION_MAX, parseAdjustResponse } from "./adjust";

const MAX_BODY = 512 * 1024;
const json = (status: number, body: unknown) => Response.json(body, { status });

export function createAdjustHandler({
  fetch: doFetch = globalThis.fetch,
  env = process.env as Record<string, string | undefined>,
  limiter = new AdjustLimiter(),
}: {
  fetch?: typeof globalThis.fetch;
  env?: Record<string, string | undefined>;
  limiter?: AdjustLimiter;
} = {}): (req: Request) => Promise<Response> {
  return async (req) => {
    const key = env.ANTHROPIC_API_KEY;
    if (!key) return json(503, { error: "Adjust is not configured" });

    const tooLarge = json(400, { error: "Request too large" });
    if (Number(req.headers.get("content-length") ?? 0) > MAX_BODY) return tooLarge;
    const text = await req.text();
    if (text.length > MAX_BODY) return tooLarge;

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
    if (!limiter.take(b.paperId)) return json(429, { error: "Adjust limit reached for this paper" });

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
      });
    } catch {
      return json(502, { error: "Claude request failed" });
    }
    if (!upstream.ok) return json(502, { error: `Claude request failed (${upstream.status})` });

    try {
      return json(200, parseAdjustResponse(graph, await upstream.json()));
    } catch (e) {
      if (e instanceof AdjustError) return json(422, { error: e.message });
      if (e instanceof SyntaxError) return json(502, { error: "Claude request failed (invalid response)" });
      throw e;
    }
  };
}
