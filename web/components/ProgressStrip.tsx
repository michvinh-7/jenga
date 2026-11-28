import { STAGES, type Stage, type StageStatus } from "../lib/events";

export default function ProgressStrip({ stages, error }: { stages: Record<Stage, StageStatus>; error: string | null }) {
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
    </div>
  );
}
