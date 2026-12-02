"use client";

import { useState, type FormEvent } from "react";
import { classifyError, type ErrorKind } from "../lib/errors";
import type { PaperSource } from "../lib/source";
import ErrorBanner from "./ErrorBanner";
import { Button } from "./ui/button";

const MAX_BYTES = 20 * 1024 * 1024;

export interface Uploaded {
  kind: "pdf" | "text" | "doi";
  /** A short label for what was sent: the file name, the DOI, or the start of the pasted text. */
  label: string;
}

export default function UploadForm({ source, onUploaded }: { source: PaperSource; onUploaded(id: string, what: Uploaded): void }) {
  const [file, setFile] = useState<File | null>(null);
  const [text, setText] = useState("");
  const [doi, setDoi] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ message: string; kind: ErrorKind } | null>(null);
  const fail = (message: string, kind: ErrorKind = "generic") => setError({ message, kind });

  async function submit(ev: FormEvent) {
    ev.preventDefault();
    if (busy) return;
    const filled = [file !== null, text.trim() !== "", doi.trim() !== ""].filter(Boolean).length;
    if (filled !== 1) return fail(filled === 0 ? "Add a PDF, paste text, or enter a DOI" : "Use only one of PDF, pasted text, or DOI");
    if (file && file.size > MAX_BYTES) return fail("PDF must be 20 MB or smaller", "unreadable");
    setError(null);
    setBusy(true);
    try {
      const { id } = await source.upload(file ? { file } : text.trim() ? { text } : { doi: doi.trim() });
      onUploaded(id, file ? { kind: "pdf", label: file.name } : text.trim() ? { kind: "text", label: text.trim().replace(/\s+/g, " ").slice(0, 80) } : { kind: "doi", label: doi.trim() });
    } catch (e) {
      fail(e instanceof Error ? e.message : "Upload failed", classifyError(e, { upload: file ? "file" : text.trim() ? "text" : "doi" }));
    } finally {
      setBusy(false);
    }
  }

  const field = "box-border min-h-11 w-full rounded-lg border border-solid border-line bg-panel px-3 py-2 text-ink";
  return (
    <form onSubmit={submit} className="upload-form grid gap-4 md:grid-cols-2">
      <label className="flex cursor-pointer flex-col items-center gap-2 justify-center rounded-lg border-2 border-dashed border-line bg-stage p-6 text-center hover:border-accent focus-within:border-accent">
        <span className="font-semibold">PDF</span>
        <span className="text-sm text-muted">{file ? file.name : "Choose a PDF, up to 20 MB"}</span>
        <input type="file" aria-label="PDF" accept="application/pdf" className="max-w-full text-sm" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
      </label>
      <div className="flex min-w-0 flex-col gap-3">
      <p className="m-0 text-sm font-bold">Or use one of these</p>
      <label className="flex flex-col gap-1.5 text-sm text-muted">
        Paste text
        <textarea className={field} value={text} onChange={(e) => setText(e.target.value)} rows={5} />
      </label>
      <label className="flex flex-col gap-1.5 text-sm text-muted">
        DOI
        <input className={field} type="text" value={doi} onChange={(e) => setDoi(e.target.value)} />
      </label>
      </div>
      <Button type="submit" variant="primary" block className="md:justify-self-start" disabled={busy}>
        {busy ? "Uploading…" : "Build tower"}
      </Button>
      {error && (
        <div className="md:col-span-2">
          <ErrorBanner kind={error.kind} message={error.message} />
        </div>
      )}
    </form>
  );
}
