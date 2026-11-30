"use client";

import { useEffect, useId, useState, type ReactNode } from "react";
import {
  clearSettings,
  DEFAULT_SETTINGS,
  loadSettings,
  MODEL_PRESETS,
  saveSettings,
  testConnection,
  validateSettings,
  type Provider,
  type Settings,
  type TestResult,
} from "../lib/settings";
import { Button } from "./ui/button";
import { ThemeToggle } from "./ThemeToggle";

const PROVIDERS: { value: Provider; title: string; body: string }[] = [
  { value: "default", title: "The site's own key", body: "Easiest. Uses the shared daily budget, which can run out." },
  { value: "anthropic", title: "Anthropic (Claude), my key", body: "You pay Anthropic directly. Your usage doesn't touch the shared budget." },
  { value: "gemini", title: "Google Gemini, my key", body: "You pay Google directly. Your usage doesn't touch the shared budget." },
];

const field = "min-h-11 w-full rounded-lg border border-solid border-line bg-panel px-3 py-2 text-ink";

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <fieldset className="m-0 flex flex-col gap-3 rounded-xl border border-solid border-line bg-panel/60 p-4">
      <legend className="px-1 font-mono text-xs uppercase tracking-[0.06em] text-muted">{title}</legend>
      {children}
    </fieldset>
  );
}

export default function SettingsForm({ apiUrl }: { apiUrl: string | null }) {
  const uid = useId();
  const [s, setS] = useState<Settings>(DEFAULT_SETTINGS);
  const [loaded, setLoaded] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [testing, setTesting] = useState(false);
  const [result, setResult] = useState<TestResult | null>(null);

  useEffect(() => {
    // Settings live in this browser only, so they can't be read during the server render.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setS(loadSettings());
    setLoaded(true);
  }, []);

  const set = <K extends keyof Settings>(k: K, v: Settings[K]) => {
    setS((cur) => ({ ...cur, [k]: v }));
    setSaved(false);
    setResult(null);
  };
  const own = s.provider !== "default";
  const presets = own ? MODEL_PRESETS[s.provider as "anthropic" | "gemini"] : [];

  function save() {
    const p = validateSettings(s);
    setProblem(p);
    if (p) return;
    saveSettings(s);
    setSaved(true);
  }

  async function test() {
    setTesting(true);
    setResult(null);
    setResult(apiUrl ? await testConnection(apiUrl, s) : { ok: false, message: "This copy of Topple has no pipeline API to test against." });
    setTesting(false);
  }

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        save();
      }}
      className="flex max-w-[640px] flex-col gap-5"
      aria-busy={!loaded}
    >
      <Group title="Who pays for the checking">
        {PROVIDERS.map((p) => (
          <label key={p.value} className="flex cursor-pointer items-start gap-3">
            <input
              type="radio"
              name={`${uid}-provider`}
              className="mt-1 size-4"
              checked={s.provider === p.value}
              onChange={() => set("provider", p.value)}
            />
            <span>
              <span className="block font-semibold">{p.title}</span>
              <span className="block text-sm text-muted">{p.body}</span>
            </span>
          </label>
        ))}
      </Group>

      {own && (
        <>
          <Group title="Your key">
            <label className="flex flex-col gap-1.5 text-sm text-muted">
              API key
              <input
                className={field}
                type="password"
                autoComplete="off"
                spellCheck={false}
                value={s.apiKey}
                onChange={(e) => set("apiKey", e.target.value)}
              />
            </label>
            <label className="flex items-start gap-3 text-sm">
              <input type="checkbox" className="mt-0.5 size-4" checked={s.remember} onChange={(e) => set("remember", e.target.checked)} />
              <span>
                Remember it on this device
                <span className="block text-muted">Off: it is forgotten when you close the tab.</span>
              </span>
            </label>
            <p className="m-0 text-sm text-muted">
              The key stays in your browser. It is sent with each check over HTTPS and is never saved on our server or in our database.
            </p>
          </Group>

          <Group title="Models">
            <label className="flex flex-col gap-1.5 text-sm text-muted">
              Reading the paper (extraction)
              <input className={field} list={`${uid}-models`} value={s.extractModel} placeholder="Site default" onChange={(e) => set("extractModel", e.target.value)} />
            </label>
            <label className="flex flex-col gap-1.5 text-sm text-muted">
              Grading the evidence
              <input className={field} list={`${uid}-models`} value={s.gradeModel} placeholder="Site default" onChange={(e) => set("gradeModel", e.target.value)} />
            </label>
            <datalist id={`${uid}-models`}>
              {presets.map((m) => (
                <option key={m} value={m} />
              ))}
            </datalist>
            <p className="m-0 text-sm text-muted">Leave blank for the site default. Check the model name with Test connection.</p>
          </Group>

          <Group title="Spend limits">
            <label className="flex flex-col gap-1.5 text-sm text-muted">
              Most one check may spend grading (USD)
              <input className={field} inputMode="decimal" value={s.runBudget} placeholder="Site default" onChange={(e) => set("runBudget", e.target.value)} />
            </label>
            <label className="flex flex-col gap-1.5 text-sm text-muted">
              Most links graded in one check
              <input className={field} inputMode="numeric" value={s.maxGradedLinks} placeholder="Site default" onChange={(e) => set("maxGradedLinks", e.target.value)} />
            </label>
            <p className="m-0 text-sm text-muted">Limits can only bring a check within what the server allows. Links left over are shown as &quot;can&apos;t verify&quot;.</p>
          </Group>
        </>
      )}

      <Group title="Other">
        <label className="flex flex-col gap-1.5 text-sm text-muted">
          Contact email for the paper registries (optional)
          <input className={field} type="email" autoComplete="email" value={s.contact} placeholder="Site default" onChange={(e) => set("contact", e.target.value)} />
        </label>
        <div className="flex items-center gap-3 text-sm">
          <ThemeToggle />
          <span className="text-muted">Light or dark theme</span>
        </div>
      </Group>

      {problem && (
        <p role="alert" className="m-0 rounded-xl border border-solid border-danger bg-danger/10 p-3 text-sm text-danger">
          {problem}
        </p>
      )}
      <div className="flex flex-wrap gap-3">
        <Button type="submit" variant="primary" block>
          Save settings
        </Button>
        {own && (
          <Button block onClick={test} disabled={testing}>
            {testing ? "Testing…" : "Test connection"}
          </Button>
        )}
        <Button
          variant="ghost"
          block
          onClick={() => {
            clearSettings();
            setS(DEFAULT_SETTINGS);
            setProblem(null);
            setResult(null);
            setSaved(false);
          }}
        >
          Forget my settings
        </Button>
      </div>
      <div role="status" aria-live="polite">
        {saved && <p className="m-0 text-ok">Saved on this device.</p>}
        {result && <p className={`m-0 ${result.ok ? "text-ok" : "text-danger"}`}>{result.message}</p>}
      </div>
    </form>
  );
}
