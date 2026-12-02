import { STAGES, type Stage, type StageStatus } from "../lib/events";
import { classifyError } from "../lib/errors";
import ErrorBanner from "./ErrorBanner";

const COPY: Record<Stage, string> = {
  parse: "Read the paper",
  extract: "Find claims and sources",
  resolve: "Look up the sources",
  check: "Check for retractions",
  grade: "Grade the evidence",
  score: "Score the tower",
};

// Shape as well as colour: a tick, a filled dot, an open ring, a cross.
const GLYPH: Record<StageStatus, string> = { done: "✓", running: "●", pending: "○", failed: "✕" };
const WORD: Record<StageStatus, string> = { done: "Done", running: "In progress", pending: "Waiting", failed: "Failed" };
const TONE: Record<StageStatus, string> = { done: "text-ok", running: "text-accent", pending: "text-muted", failed: "text-danger" };

export interface Counts {
  sources: number;
  claims: number;
  conclusions: number;
}

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** What has been found so far, taken only from node events already received. */
function found(stage: Stage, c: Counts | undefined): string | null {
  if (!c) return null;
  if (stage === "extract" && c.sources + c.claims + c.conclusions > 0) {
    return `Found ${plural(c.sources, "source", "sources")}, ${plural(c.claims, "claim", "claims")}, ${plural(c.conclusions, "conclusion", "conclusions")}`;
  }
  return null;
}

export default function ProgressStrip({
  stages,
  error,
  warnings = 0,
  counts,
}: {
  stages: Record<Stage, StageStatus>;
  error: string | null;
  warnings?: number;
  counts?: Counts;
}) {
  return (
    <div className="progress-strip mb-4 flex flex-col gap-3">
      <ol className="m-0 grid list-none gap-2 border-0 border-y border-solid border-line p-0 py-3.5 lg:grid-cols-6 lg:gap-4">
        {STAGES.map((s) => {
          const note = stages[s] === "pending" ? null : found(s, counts);
          return (
            <li key={s} data-status={stages[s]} className="flex min-w-0 items-baseline gap-2.5 text-[15px] lg:text-sm">
              <span aria-hidden="true" className={`w-4 text-center font-bold ${TONE[stages[s]]} ${stages[s] === "running" ? "animate-pulse" : ""}`}>
                {GLYPH[stages[s]]}
              </span>
              <span>
                <span className={stages[s] === "pending" ? "text-muted" : "font-medium"}>{COPY[s]}</span>
                <span className="sr-only">{`: ${WORD[stages[s]]}`}</span>
                {note && <span className="block text-sm text-muted">{note}</span>}
              </span>
            </li>
          );
        })}
      </ol>
      {error && <ErrorBanner kind={classifyError(error)} message={error} />}
      {warnings > 0 && (
        <p role="status" className="progress-warning m-0 rounded-xl border border-solid border-warn bg-warn/10 p-3 text-sm text-warn">
          {`${warnings} pipeline ${warnings === 1 ? "update" : "updates"} couldn't be read`}
        </p>
      )}
    </div>
  );
}
