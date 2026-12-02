import { validateGraph, type Graph } from "@topple/core";
import { parsePipelineEvent, type StreamEvent } from "./events";
import { ApiError } from "./errors";
import { withoutLastOverride, type TowerAction } from "./towerState";

export interface PaperSource {
  getGraph(id: string): Promise<Graph>;
  /** Delivers server events and client warnings; terminal errors (server `error`, lost connection, invalid final graph) close it. */
  subscribe(id: string, on: (e: StreamEvent) => void): () => void;
  upload(input: { file?: File; text?: string; doi?: string }): Promise<{ id: string }>;
  /** `before` is the graph the action was applied to; an undo needs it to send the list after the undo. */
  persist(id: string, a: TowerAction, before?: Graph): Promise<void>;
  reportUrl(id: string, format: "md" | "pdf"): string | null;
}

export const LOST = "Connection lost — results so far are kept";
export const NOT_FOUND = "That paper wasn't found on the server. Papers are kept for 7 days, so it may have expired.";

export function createFixtureSource(graphs: Record<string, Graph>): PaperSource {
  return {
    async getGraph(id) {
      const g = graphs[id];
      if (!g) throw new Error("Paper not found");
      return g;
    },
    subscribe(id, on) {
      let live = true;
      queueMicrotask(() => {
        if (!live) return;
        const graph = graphs[id];
        on(graph ? { type: "graph", graph } : { type: "error", message: "Paper not found" });
      });
      return () => {
        live = false;
      };
    },
    upload: () => Promise.reject(new Error("Uploads need the pipeline API")),
    persist: () => Promise.resolve(),
    reportUrl: () => null,
  };
}

export async function failure(res: Response): Promise<ApiError> {
  const text = await res.text().catch(() => "");
  let message = "";
  try {
    const body = JSON.parse(text);
    if (typeof body?.detail === "string") message = body.detail;
    else if (typeof body?.error === "string") message = body.error;
  } catch {
    message = text;
  }
  return new ApiError(message || text || `HTTP ${res.status}`, res.status);
}

export function createApiSource(
  baseUrl: string,
  deps: { fetch?: typeof fetch; EventSource?: typeof EventSource; /** Extra headers for uploads (the visitor's own provider settings). */ headers?: () => Record<string, string> } = {},
): PaperSource {
  const base = baseUrl.replace(/\/$/, "");
  const doFetch = (...a: Parameters<typeof fetch>) => (deps.fetch ?? fetch)(...a);
  const json = (body: unknown): RequestInit => ({
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const enc = encodeURIComponent;

  return {
    async getGraph(id) {
      const res = await doFetch(`${base}/papers/${enc(id)}/graph`);
      if (!res.ok) throw await failure(res);
      const g: unknown = await res.json();
      validateGraph(g);
      return g;
    },
    subscribe(id, on) {
      const ES = deps.EventSource ?? EventSource;
      const es = new ES(`${base}/papers/${enc(id)}/events`);
      let finished = false;
      const close = () => {
        finished = true;
        es.close();
      };
      es.onmessage = (m: MessageEvent) => {
        if (finished) return;
        let raw: unknown;
        try {
          raw = JSON.parse(String(m.data));
        } catch {
          on({ type: "warning", message: "Received an unreadable update from the server" });
          return;
        }
        // Malformed payloads are counted as warnings; they never fail a stage or end the stream.
        const event = parsePipelineEvent(raw);
        if (!event) {
          on({ type: "warning", message: "Received a malformed event from the pipeline" });
          return;
        }
        if (event.type === "graph") {
          close();
          try {
            validateGraph(event.graph);
          } catch (e) {
            const why = e instanceof Error ? e.message : String(e);
            on({ type: "error", stage: "score", message: `The pipeline sent an invalid graph: ${why}` });
            return;
          }
        } else if (event.type === "error") close(); // the server ends the stream after an error
        on(event);
      };
      let stopped = false;
      es.onerror = () => {
        if (finished) return;
        close();
        // An EventSource can't say why it failed. Ask once: a 404 means the paper isn't there (never made, or
        // expired), which is not a dropped connection.
        const report = (message: string) => {
          if (!stopped) on({ type: "error", message });
        };
        doFetch(`${base}/papers/${enc(id)}/graph`).then(
          (res) => report(res.status === 404 ? NOT_FOUND : LOST),
          () => report(LOST),
        );
      };
      return () => {
        stopped = true;
        close();
      };
    },
    async upload({ file, text, doi }) {
      const given = [file, text, doi].filter((v) => v !== undefined && v !== "");
      if (given.length !== 1) throw new Error("Provide exactly one of a PDF, pasted text, or a DOI");
      let init: RequestInit;
      if (file) {
        const body = new FormData();
        body.append("file", file);
        init = { method: "POST", body };
      } else init = json(text ? { text } : { doi });
      const extra = deps.headers?.() ?? {};
      if (Object.keys(extra).length > 0) init = { ...init, headers: { ...(init.headers as Record<string, string> | undefined), ...extra } };
      const res = await doFetch(`${base}/papers`, init);
      if (!res.ok) throw await failure(res);
      const out = await res.json();
      if (typeof out?.id !== "string") throw new Error("Server did not return a paper id");
      return { id: out.id };
    },
    async persist(id, a, before) {
      let path: string;
      let init: RequestInit;
      if (a.type === "pull" || a.type === "restore") {
        path = "pull";
        init = json({ node: a.id, pulled: a.type === "pull" });
      } else if (a.type === "apply") {
        path = "override";
        init = json({ ops: a.ops });
      } else if (a.type === "undo") {
        if (!before) throw new Error("Undo needs the graph it was applied to");
        path = "overrides";
        init = { ...json({ overrides: withoutLastOverride(before) }), method: "PUT" };
      } else return;
      const res = await doFetch(`${base}/papers/${enc(id)}/${path}`, init);
      if (!res.ok) throw await failure(res);
    },
    reportUrl: (id, format) => `${base}/papers/${enc(id)}/report?format=${format}`,
  };
}
