import { STAGES, type Stage, type StageStatus } from "../lib/events";

export default function ProgressStrip({
  stages,
  error,
  warnings = 0,
}: {
  stages: Record<Stage, StageStatus>;
  error: string | null;
  warnings?: number;
}) {
  return (
    <div className="progress-strip">
      <ol>
        {STAGES.map((s) => (
          <li key={s} data-status={stages[s]}>
            {s}
          </li>
        ))}
      </ol>
      {error && <p role="alert">{error}</p>}
      {warnings > 0 && (
        <p role="status" className="progress-warning">
          {`${warnings} pipeline ${warnings === 1 ? "update" : "updates"} couldn't be read`}
        </p>
      )}
    </div>
  );
}
