import { percent, type EvalSummary } from "../lib/evalSummary";

/** The headline ids, in display order. A tile appears only if the summary has its measure. */
const TILES = ["retraction_recall", "clean_flagged", "fabrication_caught"] as const;

export default function HeroNumbers({ summary }: { summary: EvalSummary | null }) {
  if (!summary) return null;
  const tiles = TILES.map((id) => summary.measures.find((m) => m.id === id)).filter((m) => m !== undefined);
  if (tiles.length === 0) return null;
  return (
    <section aria-label="Measured results" className="pb-8">
      <ul className="m-0 grid list-none grid-cols-[repeat(auto-fit,minmax(200px,1fr))] gap-3 p-0">
        {tiles.map((m) => (
          <li key={m.id} className="rounded-xl border border-solid border-line bg-panel p-4">
            <p className="m-0 font-mono text-[28px] font-bold leading-none">
              {m.numerator}
              <span className="text-muted"> of {m.denominator}</span>
            </p>
            <p className="m-0 mt-2 text-sm">{m.label}</p>
            <p className="m-0 mt-1 font-mono text-xs text-muted">{percent(m.numerator, m.denominator)}</p>
          </li>
        ))}
      </ul>
      <p className="m-0 mt-3 text-sm text-muted">
        Measured {summary.date} against Crossref&apos;s retraction records.{" "}
        <a href="/trust" className="text-accent">
          What this does and doesn&apos;t show
        </a>
      </p>
    </section>
  );
}
