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
        "inline-block rounded-md border border-solid px-2 py-0.5 text-xs font-semibold first-letter:uppercase",
        TONES[tone],
        className,
      )}
      {...props}
    />
  );
}
