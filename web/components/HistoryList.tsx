"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { clearHistory, loadHistory, maybeExpired, removePaper, RETENTION_DAYS, type HistoryEntry } from "../lib/history";
import { Badge, type BadgeTone } from "./ui/badge";
import { Button } from "./ui/button";

const STATUS: Record<HistoryEntry["status"] | "unfinished", { label: string; tone: BadgeTone }> = {
  unfinished: { label: "Unfinished", tone: "muted" },
  running: { label: "Checking", tone: "warn" },
  done: { label: "Done", tone: "ok" },
  failed: { label: "Failed", tone: "danger" },
};
const KIND: Record<HistoryEntry["source"], string> = { pdf: "PDF", text: "Pasted text", doi: "DOI" };

const when = (ms: number) =>
  new Date(ms).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });

export default function HistoryList() {
  const [entries, setEntries] = useState<HistoryEntry[] | null>(null);
  const [confirmClear, setConfirmClear] = useState(false);
  const [now] = useState(() => Date.now()); // when this page was opened: ages are measured from here

  useEffect(() => {
    // History lives in this browser only, so it can't be read during the server render.
    const read = () => setEntries(loadHistory());
    read();
    window.addEventListener("topple-history", read);
    window.addEventListener("storage", read);
    return () => {
      window.removeEventListener("topple-history", read);
      window.removeEventListener("storage", read);
    };
  }, []);

  if (entries === null) return <p className="m-0 text-muted">Loading…</p>;

  if (entries.length === 0) {
    return (
      <div className="flex max-w-[560px] flex-col items-start gap-4 rounded-xl border border-solid border-line bg-panel p-6">
        <h2 className="m-0 text-xl font-bold">No papers checked yet</h2>
        <p className="m-0 text-muted">
          Papers you check from this device will show up here, with a one-line result, so you can open a tower again.
        </p>
        <Link href="/#check" className="inline-flex min-h-11 items-center rounded-lg bg-ink px-5 font-semibold text-ground no-underline">
          Check a paper
        </Link>
      </div>
    );
  }

  return (
    <div className="flex max-w-[860px] flex-col gap-4">
      <ul className="m-0 flex list-none flex-col gap-3 p-0">
        {entries.map((e) => {
          // A check still "running" after an hour was left before it finished; opening it shows where it stands.
          const unfinished = e.status === "running" && now - e.createdAt > 3600_000;
          const st = STATUS[unfinished ? "unfinished" : e.status];
          const old = maybeExpired(e, now);
          return (
            <li key={e.id} data-id={e.id} className="flex flex-col gap-2 rounded-xl border border-solid border-line bg-panel p-4">
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone={st.tone}>{st.label}</Badge>
                <span className="font-mono text-xs text-muted">
                  {KIND[e.source]} · {when(e.createdAt)}
                </span>
              </div>
              <p className="m-0 text-lg font-semibold [overflow-wrap:anywhere]">{e.title}</p>
              {e.summary && <p className="m-0 font-mono text-xs uppercase tracking-[0.04em] text-muted">{e.summary}</p>}
              {e.atRisk !== undefined && e.conclusions !== undefined && e.conclusions > 0 && (
                <p className={`m-0 text-sm font-semibold ${e.atRisk > 0 ? "text-danger" : "text-ok"}`}>
                  {e.atRisk > 0 ? `${e.atRisk} of ${e.conclusions} conclusions at risk` : "No conclusions at risk"}
                </p>
              )}
              {old && <p className="m-0 text-sm text-muted">Checked over {RETENTION_DAYS} days ago. The server may have deleted it.</p>}
              <div className="flex flex-wrap gap-2">
                <Link
                  href={`/p/${encodeURIComponent(e.id)}`}
                  aria-label={`Open ${e.title}`}
                  className="box-border inline-flex min-h-11 items-center justify-center rounded-lg bg-ink px-4 text-sm font-semibold text-ground no-underline hover:opacity-90 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
                >
                  Open
                </Link>
                <Button variant="ghost" aria-label={`Remove ${e.title} from history`} onClick={() => removePaper(e.id)}>
                  Remove
                </Button>
              </div>
            </li>
          );
        })}
      </ul>
      <div className="flex flex-wrap items-center gap-3">
        {confirmClear ? (
          <>
            <span className="text-sm">Clear all {entries.length} from this device?</span>
            <Button
              variant="danger"
              onClick={() => {
                clearHistory();
                setConfirmClear(false);
              }}
            >
              Yes, clear
            </Button>
            <Button variant="ghost" onClick={() => setConfirmClear(false)}>
              Cancel
            </Button>
          </>
        ) : (
          <Button variant="ghost" onClick={() => setConfirmClear(true)}>
            Clear history
          </Button>
        )}
      </div>
    </div>
  );
}
