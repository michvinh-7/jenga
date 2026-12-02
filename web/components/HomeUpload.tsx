"use client";

import { useMemo } from "react";
import { useRouter } from "next/navigation";
import { recordPaper } from "../lib/history";
import { createApiSource } from "../lib/source";
import { loadSettings, settingsHeaders } from "../lib/settings";
import UploadForm from "./UploadForm";

export default function HomeUpload({ apiUrl }: { apiUrl: string }) {
  const router = useRouter();
  const source = useMemo(() => createApiSource(apiUrl, { headers: () => settingsHeaders(loadSettings()) }), [apiUrl]);
  return (
    <UploadForm
      source={source}
      onUploaded={(id, what) => {
        // Remember it on this device so it shows up in History, then open it.
        recordPaper({ id, title: what.label, source: what.kind, createdAt: Date.now(), status: "running" });
        router.push(`/p/${encodeURIComponent(id)}`);
      }}
    />
  );
}
