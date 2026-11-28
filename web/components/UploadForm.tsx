"use client";

import { useState, type FormEvent } from "react";
import type { PaperSource } from "../lib/source";

const MAX_BYTES = 20 * 1024 * 1024;

export default function UploadForm({ source, onUploaded }: { source: PaperSource; onUploaded(id: string): void }) {
  const [file, setFile] = useState<File | null>(null);
  const [text, setText] = useState("");
  const [doi, setDoi] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(ev: FormEvent) {
    ev.preventDefault();
    if (busy) return;
    const filled = [file !== null, text.trim() !== "", doi.trim() !== ""].filter(Boolean).length;
    if (filled !== 1) return setError(filled === 0 ? "Add a PDF, paste text, or enter a DOI" : "Use only one of PDF, pasted text, or DOI");
    if (file && file.size > MAX_BYTES) return setError("PDF must be 20 MB or smaller");
    setError(null);
    setBusy(true);
    try {
      const { id } = await source.upload(file ? { file } : text.trim() ? { text } : { doi: doi.trim() });
      onUploaded(id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Upload failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="upload-form">
      <label>
        PDF
        <input type="file" accept="application/pdf" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
      </label>
      <label>
        Paste text
        <textarea value={text} onChange={(e) => setText(e.target.value)} rows={5} />
      </label>
      <label>
        DOI
        <input type="text" value={doi} onChange={(e) => setDoi(e.target.value)} />
      </label>
      <button type="submit" disabled={busy}>
        {busy ? "Uploading…" : "Build tower"}
      </button>
      {error && <p role="alert">{error}</p>}
    </form>
  );
}
