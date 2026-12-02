"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { clearHistory, loadHistory, maybeExpired, removePaper, RETENTION_DAYS, type HistoryEntry } from "../lib/history";
import { Badge, type BadgeTone } from "./ui/badge";
import { Button } from "./ui/button";
import { RULED, RULED_ITEM } from "../lib/styles";
import { btnPrimary } from "./SiteHeader";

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
      <div className="flex max-w-[860px] flex-col items-start gap-4 border-0 border-t border-solid border-line pt-5">
        <h2 className="m-0 text-xl font-bold">No papers checked yet</h2>
        <p className="m-0 text-muted">
          Papers you check from this device will show up here, with a one-line result, so you can open a tower again.
        </p>
        <Link href="/#check" className={btnPrimary}>
          Check a paper
        </Link>
      </div>
    );
  }

  return (
    <div className="flex max-w-[860px] flex-col gap-4">
      <ul className={RULED}>
        {entries.map((e) => {
          // A check still "running" after an hour was left before it finished; opening it shows where it stands.
          const unfinished = e.status === "running" && now - e.createdAt > 3600_000;
          const st = STATUS[unfinished ? "unfinished" : e.status];
          const old = maybeExpired(e, now);
          return (
            <li key={e.id} data-id={e.id} className={`${RULED_ITEM} flex flex-col gap-2`}>
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone={st.tone}>{st.label}</Badge>
                <span className="text-[13px] text-muted">
                  {KIND[e.source]}, {when(e.createdAt)}
                </span>
              </div>
              <p className="m-0 text-lg font-semibold [overflow-wrap:anywhere]">{e.title}</p>
              {e.summary && <p className="m-0 text-sm text-muted">{e.summary}</p>}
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
                  className={btnPrimary}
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
