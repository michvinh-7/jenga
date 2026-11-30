import type { Override } from "@topple/core";

export function describeOverride(o: Override): string {
  const target = o.node ?? (o.edge ? `${o.edge[0]}→${o.edge[1]}` : "?");
  const value = o.value ?? o.role ?? o.verdict;
  const who = o.by === "claude" ? "Claude" : "user";
  return `${o.op} ${target}${value == null ? "" : ` → ${value}`} by ${who}: ${o.reason ? o.reason : "—"}`;
}

export default function OverrideLog({ overrides }: { overrides: Override[] }) {
  if (overrides.length === 0) return <p className="m-0 text-muted">No changes yet</p>;
  return (
    <ul className="override-log m-0 flex list-none flex-col gap-1.5 p-0 font-mono text-[13px]">
      {overrides.map((o, i) => (
        <li key={i} className="rounded-md border border-solid border-line bg-panel px-3 py-2 [overflow-wrap:anywhere]">{describeOverride(o)}</li>
      ))}
    </ul>
  );
}
