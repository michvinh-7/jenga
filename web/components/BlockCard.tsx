import type { ReactNode } from "react";
import { applyOverrides, type CitationStatus, type Edge, type GraphNode, type Override, type Verdict } from "@topple/core";
import type { TowerState } from "../lib/towerState";
import { displayName } from "../lib/names";
import EdgeOverrides from "./EdgeOverrides";
import OverrideLog from "./OverrideLog";
import OverrideMenu from "./OverrideMenu";
import { Badge, type BadgeTone } from "./ui/badge";
import { Button } from "./ui/button";
import { Sheet, SheetTitle } from "./ui/sheet";
import { Hint } from "./ui/tooltip";
import { retractionUnchecked } from "../lib/tally";

export interface BlockCardProps {
  state: TowerState;
  id: string;
  sinking: string[];
  onPull(id: string): void;
  onRestore(id: string): void;
  onClose(): void;
  onApply(ops: Override[]): void;
}

const VERDICT_WORDS: Record<Verdict, string> = {
  supported: "Supported",
  partly: "Partly supported",
  contradicted: "Contradicted",
  cant_verify: "Can't verify",
};

const STATUS_WORDS: Record<CitationStatus, string> = {
  ok: "No notices",
  corrected: "Corrected",
  concern: "Expression of concern",
  retracted: "Retracted",
  not_found: "Not found",
  unresolved: "Unresolved",
};

function noticeUrl(n: GraphNode | undefined): string | null {
  const u = n?.evidence?.notice_url;
  return typeof u === "string" && u !== "" ? u : null;
}

function evidenceText(n: GraphNode | undefined, key: string): string | null {
  const v = n?.evidence?.[key];
  return typeof v === "string" && v !== "" ? v : null;
}

function isHttp(url: string): boolean {
  try {
    const p = new URL(url).protocol;
    return p === "http:" || p === "https:";
  } catch {
    return false;
  }
}

function Notice({ url }: { url: string }) {
  return isHttp(url) ? (
    <a href={url} target="_blank" rel="noopener noreferrer" className="font-semibold text-danger underline">
      Retraction / notice
    </a>
  ) : (
    <span>
      Retraction / notice: {url}
    </span>
  );
}

const VERDICT_TONE: Record<Verdict, BadgeTone> = { supported: "ok", partly: "warn", contradicted: "danger", cant_verify: "muted" };
const STATE_TONE: Record<string, BadgeTone> = { stable: "ok", wobbling: "warn", fallen: "danger" };

/** Red panel for a retracted source; the link is the only way out and always opens in a new tab. */
function RetractedPanel({ url }: { url: string | null }) {
  return (
    <div role="note" className="mt-2 rounded-lg border border-solid border-danger bg-danger/10 p-3 text-sm">
      <p className="m-0 font-semibold text-danger">This source has been retracted.</p>
      <p className="m-0 mt-1 text-muted">Anything that rests on it can no longer count on it.</p>
      {url && (
        <p className="m-0 mt-1">
          <Notice url={url} />
        </p>
      )}
    </div>
  );
}

function CantVerifyPanel() {
  return (
    <div role="note" className="mt-2 rounded-lg border border-solid border-line bg-stage p-3 text-sm text-muted">
      <p className="m-0 font-semibold text-ink">Can&apos;t verify</p>
      <p className="m-0 mt-1">
        No text we can read was available for this source (a paywall, or no abstract), so nothing was graded. It is left out of the score and never props this block up or knocks it down.
      </p>
    </div>
  );
}

function EdgeEvidence({ edge, source }: { edge: Edge; source: GraphNode | undefined }) {
  const quote = edge.evidence?.quote;
  const url = noticeUrl(source);
  const retracted = source?.status === "retracted";
  const hasQuote = typeof quote === "string" && quote !== "";
  const unverifiable = source?.layer === "citation" && (!edge.verdict || edge.verdict === "cant_verify");
  return (
    <>
      {hasQuote && (
        <blockquote className="card-quote m-0 mt-2 border-0 border-l-2 border-solid border-accent bg-stage px-3 py-2 font-serif text-[15px] italic leading-relaxed">{`“${quote}”`}</blockquote>
      )}
      {retracted ? (
        <RetractedPanel url={url} />
      ) : (
        <>
          {!hasQuote && url && (
            <p className="m-0 mt-2 text-sm">
              <Notice url={url} />
            </p>
          )}
          {!hasQuote && !url && unverifiable && <CantVerifyPanel />}
          {!hasQuote && !url && source?.layer === "citation" && !unverifiable && <p className="m-0 mt-2 text-sm text-muted">No quote recorded</p>}
        </>
      )}
    </>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="mt-5">
      <h3 className="m-0 mb-2 text-sm font-bold">{title}</h3>
      {children}
    </section>
  );
}

export default function BlockCard({ state, id, sinking, onPull, onRestore, onClose, onApply }: BlockCardProps) {
  const applied = applyOverrides(state.graph).graph;
  const byId = new Map(applied.nodes.map((n) => [n.id, n]));
  const node = byId.get(id);
  if (!node) return null;
  const result = state.results[id];
  const incoming = applied.edges.filter((e) => e.to === id);
  const above = applied.edges.filter((e) => e.from === id).map((e) => displayName(byId.get(e.to), e.to));
  const pulled = (state.graph.pulled ?? []).includes(id);
  const layer = node.layer;
  const own = (state.graph.overrides ?? []).filter((o) => o.node === id || (o.edge?.includes(id) ?? false));
  const showSunk = result?.state === "wobbling" || result?.state === "fallen";
  const ownUrl = layer === "citation" ? noticeUrl(node) : null;
  // "stable" would read as a clean bill of health, which nobody gave this source.
  const unchecked = result?.state === "stable" && retractionUnchecked(node);
  const stateWord = unchecked ? "not checked" : (result?.state ?? "unknown");

  return (
    <Sheet open onClose={onClose} label="Block details">
      <div className="flex items-start justify-between gap-3">
        <SheetTitle>{displayName(node, id)}</SheetTitle>
        <Button variant="ghost" onClick={onClose}>
          Close
        </Button>
      </div>
      {state.error && <p role="alert" className="mt-2 text-danger">{state.error}</p>}
      <p className="m-0 mt-3 flex flex-wrap items-center gap-2">
        <Hint text="Weakest-link score from the sources this block rests on, 0 to 1.">
          <Badge tone={STATE_TONE[stateWord] ?? "muted"} tabIndex={0}>{stateWord}</Badge>
        </Hint>
        <span className="text-sm tabular-nums text-muted">score {result?.score == null ? "—" : result.score.toFixed(2)}</span>
      </p>
      {node.doi && layer === "citation" && <p className="m-0 mt-2 break-all font-mono text-xs text-muted">DOI {node.doi}</p>}

      {incoming.length > 0 ? (
        <Section title="Evidence">
          <ul className="card-edges m-0 flex list-none flex-col gap-4 p-0">
            {incoming.map((e) => {
              const src = byId.get(e.from);
              return (
                <li key={`${e.from}->${e.to}`} data-edge={`${e.from}->${e.to}`} className="[overflow-wrap:anywhere]">
                  <div className="flex flex-wrap items-center gap-2">
                    {e.verdict ? <Badge tone={VERDICT_TONE[e.verdict]}>{VERDICT_WORDS[e.verdict]}</Badge> : null}
                    <strong>{displayName(src, e.from)}</strong>
                    <span className="text-sm text-muted">({e.role})</span>
                  </div>
                  <EdgeEvidence edge={e} source={src} />
                  <EdgeOverrides edge={e} source={src} onApply={onApply} />
                </li>
              );
            })}
          </ul>
        </Section>
      ) : (
        layer === "citation" && (
          <Section title="Status">
            <p className="m-0">
              {node?.status === "ok" && node.evidence?.notice_check === "unavailable"
                ? "Retraction check unavailable"
                : node?.status
                  ? STATUS_WORDS[node.status]
                  : "Unresolved"}
            </p>
            {retractionUnchecked(node) && (
              <p className="m-0 mt-2 text-sm text-muted">
                {node.doi
                  ? "The retraction search for this DOI did not get a complete answer."
                  : "This record has no DOI, so retraction notices can't be searched."}{" "}
                It counts as healthy in the score, but that has not been confirmed.
              </p>
            )}
            {node.status === "retracted" ? (
              <RetractedPanel url={ownUrl} />
            ) : (
              ownUrl && (
                <p className="m-0 mt-2">
                  <Notice url={ownUrl} />
                </p>
              )
            )}
          </Section>
        )
      )}

      {layer === "citation" && evidenceText(node, "lookup_reason") && (
        <Section title="Why it wasn't recognised">
          <p className="m-0 [overflow-wrap:anywhere]">{evidenceText(node, "lookup_reason")}</p>
        </Section>
      )}
      {layer === "citation" && evidenceText(node, "reference") && (
        <Section title="Reference as printed">
          <p className="m-0 [overflow-wrap:anywhere]">{evidenceText(node, "reference")}</p>
        </Section>
      )}

      {showSunk && (
        <Section title="What sank it">
          {sinking.length > 0 ? (
            <ul className="m-0 pl-5">
              {sinking.map((s) => (
                <li key={s}>{displayName(byId.get(s), s)}</li>
              ))}
            </ul>
          ) : (
            <p className="m-0">No single source identified</p>
          )}
        </Section>
      )}

      <Section title="Holds up">
        {above.length > 0 ? (
          <ul className="m-0 pl-5">
            {above.map((n, i) => (
              <li key={i}>{n}</li>
            ))}
          </ul>
        ) : (
          <p className="m-0">Nothing above it</p>
        )}
      </Section>

      <Section title="Changes to this block">
        <OverrideLog overrides={own} />
      </Section>

      <OverrideMenu key={id} state={state} id={id} onApply={onApply} />

      {layer !== "conclusion" && (
        <div className="mt-5">
          {pulled ? (
            <Button variant="primary" block onClick={() => onRestore(id)}>
              Restore
            </Button>
          ) : (
            <Button variant="primary" block onClick={() => onPull(id)}>
              Pull
            </Button>
          )}
        </div>
      )}
    </Sheet>
  );
}
