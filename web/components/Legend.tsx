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
    <section aria-label="Legend" className={`box-border w-[190px] rounded-[10px] border border-solid border-line bg-panel/90 px-4 py-3.5 ${className}`}>
      <p className="m-0 mb-2.5 font-mono text-xs uppercase tracking-[0.06em] text-muted">Legend</p>
      <ul className="m-0 flex list-none flex-col gap-1.5 p-0 text-[13px]">
        {LEGEND_STATES.map((s) => (
          <li key={s.label}>
            <Swatch bg={s.bg} />
            {s.label}
          </li>
        ))}
      </ul>
      <p className="m-0 mt-2.5 text-xs text-muted">Hover to see what holds a block. Click for the evidence. Double-click to pull it.</p>
    </section>
  );
}
