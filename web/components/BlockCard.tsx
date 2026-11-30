import { applyOverrides, type CitationStatus, type Edge, type GraphNode, type Override, type Verdict } from "@topple/core";
import type { TowerState } from "../lib/towerState";
import { displayName } from "../lib/names";
import EdgeOverrides from "./EdgeOverrides";
import OverrideLog from "./OverrideLog";
import OverrideMenu from "./OverrideMenu";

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
    <a href={url} target="_blank" rel="noopener noreferrer">
      Retraction / notice
    </a>
  ) : (
    <span>
      Retraction / notice: {url}
    </span>
  );
}

function EdgeEvidence({ edge, source }: { edge: Edge; source: GraphNode | undefined }) {
  const quote = edge.evidence?.quote;
  if (typeof quote === "string" && quote !== "") return <span className="card-quote">{`“${quote}”`}</span>;
  const url = noticeUrl(source);
  if (url) return <Notice url={url} />;
  if (source?.layer !== "citation") return null;
  if (!edge.verdict || edge.verdict === "cant_verify") return <span>Can't verify — no gradeable text</span>;
  return <span>No quote recorded</span>;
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

  return (
    <aside className="block-card" aria-label="Block details">
      <button type="button" className="card-close" onClick={onClose}>
        Close
      </button>
      <h2>{displayName(node, id)}</h2>
      {state.error && <p role="alert">{state.error}</p>}
      <p>
        <strong>{result?.state ?? "unknown"}</strong>, score {result?.score == null ? "—" : result.score.toFixed(2)}
      </p>

      {incoming.length > 0 ? (
        <section>
          <h3>Evidence</h3>
          <ul className="card-edges">
            {incoming.map((e) => {
              const src = byId.get(e.from);
              return (
                <li key={`${e.from}->${e.to}`} data-edge={`${e.from}->${e.to}`}>
                  <div>
                    <strong>{displayName(src, e.from)}</strong> ({e.role}
                    {e.verdict ? `, ${VERDICT_WORDS[e.verdict]}` : ""})
                  </div>
                  <div>
                    <EdgeEvidence edge={e} source={src} />
                  </div>
                  <EdgeOverrides edge={e} source={src} onApply={onApply} />
                </li>
              );
            })}
          </ul>
        </section>
      ) : (
        layer === "citation" && (
          <section>
            <h3>Status</h3>
            <p>{node?.status ? STATUS_WORDS[node.status] : "Unresolved"}</p>
            {ownUrl && (
              <p>
                <Notice url={ownUrl} />
              </p>
            )}
          </section>
        )
      )}

      {showSunk && (
        <section>
          <h3>What sank it</h3>
          {sinking.length > 0 ? (
            <ul>
              {sinking.map((s) => (
                <li key={s}>{displayName(byId.get(s), s)}</li>
              ))}
            </ul>
          ) : (
            <p>No single source identified</p>
          )}
        </section>
      )}

      <section>
        <h3>Holds up</h3>
        {above.length > 0 ? (
          <ul>
            {above.map((n, i) => (
              <li key={i}>{n}</li>
            ))}
          </ul>
        ) : (
          <p>Nothing above it</p>
        )}
      </section>

      <section>
        <h3>Changes to this block</h3>
        <OverrideLog overrides={own} />
      </section>

      <OverrideMenu key={id} state={state} id={id} onApply={onApply} />

      {layer !== "conclusion" &&
        (pulled ? (
          <button type="button" onClick={() => onRestore(id)}>
            Restore
          </button>
        ) : (
          <button type="button" onClick={() => onPull(id)}>
            Pull
          </button>
        ))}
    </aside>
  );
}
