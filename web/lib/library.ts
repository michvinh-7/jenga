import { ADMIN_HEADER } from "./admin";
import { recordPaper } from "./history";
import { failure } from "./source";

/** One finished paper in the shared library (what the server lists; never the tower itself). */
export interface LibraryPaper {
  id: string;
  title: string;
  doi: string | null;
  /** ISO time the paper was checked. */
  createdAt: string;
  sources: number;
  claims: number;
  conclusions: number;
  retracted: number;
  /** How it was checked. Visitors only ever see "doi"; the owner's view also lists uploads. */
  source: "doi" | "pdf" | "text";
}

interface Deps {
  fetch?: typeof fetch;
  /** The owner's token (X-Topple-Admin). Empty or missing = the visitor's view. */
  adminToken?: string;
}

const adminHeaders = (d: Deps): Record<string, string> => (d.adminToken ? { [ADMIN_HEADER]: d.adminToken } : {});

const isObj = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);
const count = (v: unknown): v is number => typeof v === "number" && Number.isInteger(v) && v >= 0;

function parsePaper(raw: unknown): LibraryPaper | null {
  if (!isObj(raw) || typeof raw.id !== "string" || !raw.id || typeof raw.title !== "string" || typeof raw.created_at !== "string") return null;
  if (!count(raw.sources) || !count(raw.claims) || !count(raw.conclusions) || !count(raw.retracted)) return null;
  return {
    id: raw.id,
    title: raw.title.slice(0, 300),
    doi: typeof raw.doi === "string" ? raw.doi : null,
    createdAt: raw.created_at,
    sources: raw.sources,
    claims: raw.claims,
    conclusions: raw.conclusions,
    retracted: raw.retracted,
    source: raw.source === "pdf" || raw.source === "text" ? raw.source : "doi",
  };
}

/** Finished papers matching `query` (every word, in the title or DOI); newest first. A malformed row is dropped. */
export async function searchLibrary(base: string, query: string, deps: Deps = {}): Promise<LibraryPaper[]> {
  const url = `${base.replace(/\/$/, "")}/library?q=${encodeURIComponent(query.trim())}&limit=50`;
  const res = await (deps.fetch ?? fetch)(url, { headers: adminHeaders(deps) });
  if (!res.ok) throw await failure(res);
  const body: unknown = await res.json();
  if (!Array.isArray(body)) throw new Error("The server sent a list we couldn't read");
  return body.map(parsePaper).filter((p): p is LibraryPaper => p !== null);
}

/** Open a library paper as your own copy, so pulling things never changes the shared one. Returns the copy's id. */
export async function openLibraryPaper(base: string, id: string, deps: Deps = {}): Promise<string> {
  const res = await (deps.fetch ?? fetch)(`${base.replace(/\/$/, "")}/library/${encodeURIComponent(id)}/open`, { method: "POST", headers: adminHeaders(deps) });
  if (!res.ok) throw await failure(res);
  const out: unknown = await res.json();
  if (!isObj(out) || typeof out.id !== "string" || !out.id) throw new Error("The server didn't return a paper id");
  return out.id;
}

/** Put an opened copy in this device's History so it can be found again. */
export function rememberOpened(id: string, title: string, source: "doi" | "pdf" | "text" = "doi"): void {
  recordPaper({ id, title, source, createdAt: Date.now(), status: "done" });
}
