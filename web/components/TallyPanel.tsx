import type { Tally } from "../lib/tally";
import { Swatch } from "./Legend";

const noun = (n: number, one: string, many: string) => (n === 1 ? one : many);

export default function TallyPanel({ tally, className = "" }: { tally: Tally; className?: string }) {
  const rows = [
    { n: tally.retracted, text: `${tally.retracted} ${noun(tally.retracted, "source", "sources")} retracted`, bg: "var(--block-fallen)" },
    { n: tally.notFound, text: `${tally.notFound} ${noun(tally.notFound, "source", "sources")} not found`, bg: "var(--block-unscored)" },
    { n: tally.unresolved, text: `${tally.unresolved} ${noun(tally.unresolved, "source", "sources")} couldn't be looked up`, bg: "var(--block-unscored)" },
    { n: tally.cantVerify, text: `${tally.cantVerify} ${noun(tally.cantVerify, "link", "links")} can't verify`, bg: "var(--block-wobbling)" },
  ].filter((r) => r.n > 0);
  const risk = tally.conclusionsAtRisk > 0;
  // Nothing was looked up at all: "no conclusions at risk" would be a false all-clear.
  const unchecked = tally.sources > 0 && tally.unresolved === tally.sources;
  return (
    <section aria-label="What this check found" className={`box-border w-[230px] rounded-[10px] border border-solid border-line bg-panel/90 px-4 py-3.5 ${className}`}>
      <p className="m-0 mb-2.5 font-mono text-xs uppercase tracking-[0.06em] text-muted">What this check found</p>
      <ul className="m-0 flex list-none flex-col gap-1.5 p-0 text-sm">
        {rows.map((r) => (
          <li key={r.text}>
            <Swatch bg={r.bg} />
            {r.text}
          </li>
        ))}
        <li className={`font-semibold ${rows.length ? "mt-1.5 border-0 border-t border-solid border-line pt-2" : ""} ${risk ? "text-danger" : unchecked ? "text-muted" : "text-ok"}`}>
          {risk
            ? `${tally.conclusionsAtRisk} of ${tally.conclusions} conclusions at risk`
            : unchecked
              ? "Nothing could be checked"
              : tally.conclusions > 0
              ? "No conclusions at risk"
              : "No conclusions yet"}
        </li>
      </ul>
    </section>
  );
}
