import type { Override } from "@topple/core";

export function describeOverride(o: Override): string {
  const target = o.node ?? (o.edge ? `${o.edge[0]}→${o.edge[1]}` : "?");
  const value = o.value ?? o.role ?? o.verdict;
  const who = o.by === "claude" ? "Claude" : "user";
  return `${o.op} ${target}${value == null ? "" : ` → ${value}`} by ${who}: ${o.reason ? o.reason : "—"}`;
}

export default function OverrideLog({ overrides }: { overrides: Override[] }) {
  if (overrides.length === 0) return <p>No changes yet</p>;
  return (
    <ul className="override-log">
      {overrides.map((o, i) => (
        <li key={i}>{describeOverride(o)}</li>
      ))}
    </ul>
  );
}
