import type { ButtonHTMLAttributes } from "react";
import { cn } from "../../lib/utils";

export type ButtonVariant = "primary" | "secondary" | "ghost" | "danger";

const VARIANTS: Record<ButtonVariant, string> = {
  primary: "border-transparent bg-ink text-ground hover:opacity-90",
  secondary: "border-line bg-transparent text-ink hover:border-accent",
  ghost: "border-transparent bg-transparent text-muted hover:text-ink",
  danger: "border-danger bg-transparent text-danger hover:bg-danger/10",
};

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  /** Full width on phones (a 44 px tap target), natural width from `sm` up. */
  block?: boolean;
}

/** Hand-written (not the shadcn CLI) with the Topple tokens. 44 px tall on phones. */
export function Button({ variant = "secondary", block = false, className, type = "button", ...props }: ButtonProps) {
  return (
    <button
      type={type}
      className={cn(
        "box-border inline-flex min-h-11 cursor-pointer items-center justify-center gap-2 rounded-lg border border-solid px-4 text-sm font-semibold",
        "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:cursor-not-allowed disabled:opacity-50",
        VARIANTS[variant],
        block && "w-full sm:w-auto",
        className,
      )}
      {...props}
    />
  );
}
