import Link from "next/link";
import { WORDMARK } from "../lib/site";
import { ThemeToggle } from "./ThemeToggle";

const NAV = [
  { href: "/#demo", label: "Demo" },
  { href: "/#how", label: "How it works" },
  { href: "/live", label: "Topple Live" },
  { href: "/trust", label: "Trust" },
];

export const btnPrimary =
  "box-border inline-flex min-h-11 items-center justify-center rounded-lg border border-solid border-ink bg-ink px-5 text-[15px] font-semibold text-ground no-underline hover:opacity-90 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent";
export const btnSecondary =
  "box-border inline-flex min-h-11 items-center justify-center rounded-lg border border-solid border-line bg-transparent px-5 text-[15px] font-semibold text-ink no-underline hover:border-accent focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent";

function Mark() {
  return (
    <svg aria-hidden="true" width="28" height="28" viewBox="0 0 28 28">
      <rect x="0" y="18" width="12" height="8" rx="1" fill="var(--block-holds)" />
      <rect x="14" y="18" width="12" height="8" rx="1" fill="var(--block-fallen)" transform="rotate(8 20 22)" />
      <rect x="4" y="9" width="12" height="8" rx="1" fill="var(--block-wobbling)" transform="rotate(-4 10 13)" />
      <rect x="12" y="0" width="12" height="8" rx="1" fill="var(--block-wobbling)" transform="rotate(7 18 4)" />
    </svg>
  );
}

export default function SiteHeader() {
  return (
    <header className="flex items-center justify-between gap-3 border-0 border-b border-solid border-line py-3.5 sm:flex-wrap sm:gap-4">
      <div className="flex items-center gap-3">
        <Mark />
        <span className="text-xl font-extrabold [font-stretch:118%]">{WORDMARK}</span>
      </div>
      <nav aria-label="Main" className="flex items-center gap-x-2 sm:flex-wrap sm:gap-x-7 sm:gap-y-2">
        {NAV.map((n) => (
          <a
            key={n.href}
            href={n.href}
            className="hidden min-h-11 items-center font-medium sm:inline-flex text-ink no-underline hover:text-accent focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
          >
            {n.label}
          </a>
        ))}
        <a
          href="/history"
          className="inline-flex min-h-11 items-center font-medium text-ink no-underline hover:text-accent focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
        >
          History
        </a>
        <a
          href="/settings"
          className="inline-flex min-h-11 items-center font-medium text-ink no-underline hover:text-accent focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
        >
          Settings
        </a>
        <ThemeToggle />
        {/* Hidden on phones: the hero's own button is right below, and the header has no room for it. */}
        <Link href="/#check" className={`${btnPrimary} px-5 max-sm:hidden`}>
          Check a paper
        </Link>
      </nav>
    </header>
  );
}
