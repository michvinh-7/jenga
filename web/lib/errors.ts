import { LOST } from "./source";

/** A failed API call. `status` is the HTTP status; `message` is the server's own text, shown verbatim. */
export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
    this.name = "ApiError";
  }
}

export type ErrorKind = "unavailable" | "limit" | "lost" | "unreadable" | "hidden" | "generic";

/**
 * Map a real condition to a banner. Only conditions that exist today: HTTP 429 (rate limit), 503 and a network
 * failure (unavailable), 400/413/415 on a PDF upload (unreadable file), and the stream's lost-connection message.
 */
export function classifyError(error: unknown, ctx: { upload?: "file" | "text" | "doi" } = {}): ErrorKind {
  if (error instanceof ApiError) {
    if (error.status === 429) return "limit";
    if (error.status === 503) return "unavailable";
    if (ctx.upload === "file" && [400, 413, 415].includes(error.status)) return "unreadable";
    return "generic";
  }
  if (error instanceof TypeError) return "unavailable"; // fetch could not reach the server
  if (typeof error === "string" && error === LOST) return "lost";
  if (error instanceof Error && error.message === LOST) return "lost";
  return "generic";
}
