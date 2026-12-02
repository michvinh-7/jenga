const hatch = "repeating-linear-gradient(135deg, var(--block-unscored-stripe) 0 3px, var(--block-unscored) 3px 6px)";

export const LEGEND_STATES = [
  { label: "Holds", bg: "var(--block-holds)" },
  { label: "Wobbling", bg: "var(--block-wobbling)" },
  { label: "Fallen or retracted", bg: "var(--block-fallen)" },
  { label: "Not found", bg: hatch },
  { label: "The paper's own data", bg: "var(--block-own)" },
];

export function Swatch({ bg }: { bg: string }) {
  return <i aria-hidden="true" className="mr-2 inline-block size-3.5 rounded-sm align-[-2px]" style={{ background: bg }} />;
}

export default function Legend({ className = "" }: { className?: string }) {
  return (
    <section aria-label="Legend" className={`box-border w-full min-w-0 rounded-[10px] border border-solid border-line bg-panel/90 px-4 py-3.5 sm:w-[190px] ${className}`}>
      <p className="m-0 mb-2.5 font-mono text-xs uppercase tracking-[0.06em] text-muted">Legend</p>
      <ul tabIndex={0} aria-label="Legend states" className="m-0 flex list-none gap-x-4 gap-y-1.5 overflow-x-auto p-0 pb-1 text-[13px] sm:flex-col sm:overflow-visible sm:pb-0 focus-visible:outline-2 focus-visible:outline-accent">
        {LEGEND_STATES.map((s) => (
          <li key={s.label} className="shrink-0 whitespace-nowrap sm:whitespace-normal">
            <Swatch bg={s.bg} />
            {s.label}
          </li>
        ))}
      </ul>
      <p className="m-0 mt-2.5 hidden text-xs text-muted sm:block">Hover to see what holds a block. Click for the evidence. Double-click to pull it.</p>
    </section>
  );
}
