import type { ReactNode } from "react";
import type { ErrorKind } from "../lib/errors";

const TITLES: Record<ErrorKind, string | null> = {
  unavailable: "Checking isn't available right now",
  limit: "Limit reached",
  lost: null, // the message itself says it
  unreadable: "We couldn't read that PDF",
  hidden: null,
  generic: null,
};

/**
 * A banner for one failure. The title is our own wording for the kind; `message` is the server's text and is
 * shown verbatim as plain text (the wire contract), never as markup.
 */
export default function ErrorBanner({ kind, message, children }: { kind: ErrorKind; message?: string | null; children?: ReactNode }) {
  const title = TITLES[kind];
  return (
    <div
      role="alert"
      data-kind={kind}
      className="flex items-start gap-3 rounded-xl border border-solid border-danger bg-danger/10 p-3.5 text-sm"
    >
      <span aria-hidden="true" className="font-bold text-danger">
        {kind === "lost" ? "↯" : "!"}
      </span>
      <div className="min-w-0 [overflow-wrap:anywhere]">
        {title && <p className="m-0 font-semibold text-danger">{title}</p>}
        {message && <p className={`m-0 ${title ? "mt-1 text-muted" : ""}`}>{message}</p>}
        {children}
      </div>
    </div>
  );
}
