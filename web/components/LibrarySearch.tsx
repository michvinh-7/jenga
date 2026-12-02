"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { openLibraryPaper, rememberOpened, searchLibrary, type LibraryPaper } from "../lib/library";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";

const when = (iso: string) => {
  const t = Date.parse(iso);
  return Number.isNaN(t) ? "" : new Date(t).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
};

/** Search the papers already checked on the server and open one without paying for a new check. */
export default function LibrarySearch({ apiUrl, fetchFn }: { apiUrl: string; fetchFn?: typeof fetch }) {
  const router = useRouter();
  const [query, setQuery] = useState("");
  const [papers, setPapers] = useState<LibraryPaper[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [opening, setOpening] = useState<string | null>(null);
  const latest = useRef(0);

  useEffect(() => {
    const mine = ++latest.current;
    // Wait for a pause in typing; the first load (empty query) goes straight out.
    const timer = setTimeout(() => {
      searchLibrary(apiUrl, query, { fetch: fetchFn })
        .then((rows) => {
          if (mine !== latest.current) return; // a newer search is already under way
          setPapers(rows);
          setError(null);
        })
        .catch((e: unknown) => {
          if (mine !== latest.current) return;
          setError(e instanceof Error ? e.message : "Couldn't reach the library");
        });
    }, query ? 300 : 0);
    return () => clearTimeout(timer);
  }, [apiUrl, query, fetchFn]);

  async function open(p: LibraryPaper) {
    setOpening(p.id);
    setError(null);
    try {
      const id = await openLibraryPaper(apiUrl, p.id, { fetch: fetchFn });
      rememberOpened(id, p.title);
      router.push(`/p/${encodeURIComponent(id)}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't open that paper");
      setOpening(null);
    }
  }

  return (
    <section aria-labelledby="library-h" className="mb-10">
      <h2 id="library-h" className="m-0 text-xl font-bold">Search checked papers</h2>
      <p className="mb-3 mt-1 max-w-[640px] text-muted">
        Papers anyone has already checked by DOI, plus the demo. Open one to get its tower straight away, as your own copy. Papers people upload as a file or paste are never listed.
      </p>
      <label htmlFor="library-q" className="sr-only">Search by title or DOI</label>
      <input
        id="library-q"
        type="search"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        placeholder="Search by title or DOI"
        autoComplete="off"
        className="box-border min-h-11 w-full max-w-[560px] rounded-lg border border-solid border-line bg-panel px-3 text-ink"
      />
      <div aria-live="polite" className="mt-3">
        {error && <p role="alert" className="m-0 text-danger">{error}</p>}
        {!error && papers === null && <p className="m-0 text-muted">Loading…</p>}
        {!error && papers?.length === 0 && (
          <p className="m-0 text-muted">{query.trim() ? "No checked paper matches that." : "No papers have been checked yet."}</p>
        )}
      </div>
      {papers && papers.length > 0 && (
        <ul className="m-0 mt-3 flex list-none flex-col gap-3 p-0">
          {papers.map((p) => (
            <li key={p.id} data-id={p.id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-solid border-line bg-panel p-4">
              <div className="min-w-0 flex-1">
                <p className="m-0 font-semibold [overflow-wrap:anywhere]">{p.title}</p>
                <p className="m-0 mt-1 text-sm text-muted [overflow-wrap:anywhere]">
                  {[p.doi, when(p.createdAt), `${p.sources} sources`, `${p.claims} claims`, `${p.conclusions} conclusions`].filter(Boolean).join(" · ")}
                </p>
              </div>
              {p.retracted > 0 && <Badge tone="danger">{p.retracted} retracted</Badge>}
              <Button disabled={opening !== null} onClick={() => open(p)} aria-label={`Open ${p.title}`}>
                {opening === p.id ? "Opening…" : "Open"}
              </Button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
