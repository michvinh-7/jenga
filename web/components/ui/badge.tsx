import type { HTMLAttributes } from "react";
import { cn } from "../../lib/utils";

export type BadgeTone = "ok" | "warn" | "danger" | "muted";

const TONES: Record<BadgeTone, string> = {
  ok: "border-ok text-ok",
  warn: "border-warn text-warn",
  danger: "border-danger text-danger",
  muted: "border-line text-muted",
};

/** A small outlined label. The words carry the meaning; colour only backs them up. */
export function Badge({ tone = "muted", className, ...props }: HTMLAttributes<HTMLSpanElement> & { tone?: BadgeTone }) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full border border-solid px-2.5 py-0.5 font-mono text-xs uppercase tracking-[0.04em]",
        TONES[tone],
        className,
      )}
      {...props}
    />
  );
}
