"use client";

import { useEffect, useId, useState } from "react";
import { adminTokenRemembered, clearAdminToken, loadAdminToken, saveAdminToken } from "../lib/admin";
import { Button } from "./ui/button";

/** Owner access: with the server's ADMIN_TOKEN, History's library also lists uploaded papers. */
export default function AdminTokenForm() {
  const uid = useId();
  const [token, setToken] = useState("");
  const [remember, setRemember] = useState(true);
  const [on, setOn] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  useEffect(() => {
    // The token lives in this browser only, so it can't be read during the server render.
    /* eslint-disable react-hooks/set-state-in-effect */
    const t = loadAdminToken();
    setOn(!!t);
    if (t) setRemember(adminTokenRemembered());
    /* eslint-enable react-hooks/set-state-in-effect */
  }, []);

  return (
    <form
      aria-labelledby={`${uid}-h`}
      className="mt-10 flex max-w-[640px] flex-col gap-3 rounded-xl border border-solid border-line bg-panel/60 p-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (!token.trim()) return setNote("Paste the token first.");
        saveAdminToken(token, remember);
        setToken("");
        setOn(true);
        setNote("Saved. History's library now lists uploaded papers too.");
      }}
    >
      <h2 id={`${uid}-h`} className="m-0 font-mono text-xs uppercase tracking-[0.06em] text-muted">Owner access</h2>
      <p className="m-0 text-sm text-muted">
        For the person running this site. With the server&apos;s admin token, History&apos;s library also lists papers people uploaded. Leave this empty if that isn&apos;t you.
        {on && <strong className="text-ink"> A token is saved on this device.</strong>}
      </p>
      <label className="flex flex-col gap-1.5 text-sm text-muted">
        Admin token
        <input
          type="password"
          autoComplete="off"
          value={token}
          placeholder={on ? "Saved — paste a new one to replace it" : ""}
          onChange={(e) => { setToken(e.target.value); setNote(null); }}
          className="box-border min-h-11 w-full rounded-lg border border-solid border-line bg-panel px-3 py-2 text-ink"
        />
      </label>
      <label className="flex items-center gap-2 text-sm text-muted">
        <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
        Keep it on this device (otherwise until this tab closes)
      </label>
      <div className="flex flex-wrap gap-3">
        <Button type="submit" variant="primary">Save token</Button>
        {on && (
          <Button onClick={() => { clearAdminToken(); setOn(false); setNote("Removed from this device."); }}>
            Remove token
          </Button>
        )}
      </div>
      <div role="status" aria-live="polite">{note && <p className="m-0 text-sm text-ok">{note}</p>}</div>
    </form>
  );
}
