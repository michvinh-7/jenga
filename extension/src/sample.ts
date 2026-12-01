// Demo mode: a saved result bundled with the extension (static/sample.json), so the panel can be
// shown with no server. It is illustrative until replaced by a real check saved with
// `python -m topple_pipeline.live_eval --save-sample extension/static/sample.json`.
import { CheckError, parseResponse, type CheckResponse } from "./api";

export interface Sample {
  text: string;
  result: CheckResponse;
  illustrative: boolean;
  note: string;
}

export function parseSample(body: unknown): Sample {
  const o = body as Partial<Record<keyof Sample, unknown>> | null;
  if (!o || typeof o.text !== "string") throw new CheckError("The bundled sample is unreadable");
  return {
    text: o.text,
    result: parseResponse(o.result),
    illustrative: o.illustrative !== false,  // anything not explicitly real is treated as made up
    note: typeof o.note === "string" ? o.note : "",
  };
}

export async function loadSample(fetchImpl: typeof fetch = fetch, url = "sample.json"): Promise<Sample> {
  const resp = await fetchImpl(url);
  if (!resp.ok) throw new CheckError("The bundled sample is missing");
  return parseSample(await resp.json());
}
