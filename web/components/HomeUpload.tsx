"use client";

import { useMemo } from "react";
import { useRouter } from "next/navigation";
import { createApiSource } from "../lib/source";
import { loadSettings, settingsHeaders } from "../lib/settings";
import UploadForm from "./UploadForm";

export default function HomeUpload({ apiUrl }: { apiUrl: string }) {
  const router = useRouter();
  const source = useMemo(() => createApiSource(apiUrl, { headers: () => settingsHeaders(loadSettings()) }), [apiUrl]);
  return <UploadForm source={source} onUploaded={(id) => router.push(`/p/${encodeURIComponent(id)}`)} />;
}
