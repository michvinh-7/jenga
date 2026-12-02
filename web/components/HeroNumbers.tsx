import { percent, type EvalSummary } from "../lib/evalSummary";
import { SECTION_TITLE, SPLIT } from "../lib/styles";

/** The headline ids, in display order. A row appears only if the summary has its measure. */
const TILES = ["retraction_recall", "clean_flagged", "fabrication_caught"] as const;

export default function HeroNumbers({ summary }: { summary: EvalSummary | null }) {
  if (!summary) return null;
  const tiles = TILES.map((id) => summary.measures.find((m) => m.id === id)).filter((m) => m !== undefined);
  if (tiles.length === 0) return null;
  return (
    <section aria-labelledby="measured" className={`${SPLIT} pt-10`}>
      <h2 id="measured" className={SECTION_TITLE}>Measured results</h2>
      <div>
        <table className="w-full border-collapse text-left tabular-nums">
          <tbody>
            {tiles.map((m) => (
              <tr key={m.id} className="border-0 border-y border-solid border-line">
                <th scope="row" className="py-3 pr-4 text-left font-medium">{m.label}</th>
                <td className="whitespace-nowrap py-3 pr-4 text-right text-lg font-bold [font-stretch:115%] max-sm:text-base">
                  {m.numerator} of {m.denominator}
                </td>
                <td className="w-16 py-3 text-right text-sm text-muted">{percent(m.numerator, m.denominator)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="m-0 mt-3 text-sm text-muted">
          Measured {summary.date} against Crossref&apos;s retraction records.{" "}
          <a href="/trust" className="text-accent">
            What this does and doesn&apos;t show
          </a>
        </p>
      </div>
    </section>
  );
}
