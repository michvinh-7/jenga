"use client";

import { useState } from "react";
import type { Override } from "@jenga/core";
import { INSTRUCTION_MAX } from "../lib/adjust";
import { previewOps, type TowerState } from "../lib/towerState";
import OverrideLog from "./OverrideLog";

interface Proposal {
  ops: Override[];
  note: string;
}

export default function AdjustPanel({
  state,
  paperId,
  onAccept,
  onPreview,
  fetch: doFetch,
}: {
  state: TowerState;
  paperId: string;
  onAccept(ops: Override[]): void;
  onPreview(changed: string[] | null): void;
  fetch?: typeof globalThis.fetch;
}) {
  const [instruction, setInstruction] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [proposal, setProposal] = useState<Proposal | null>(null);

  const clear = () => {
    setProposal(null);
    onPreview(null);
  };

  async function ask() {
    setLoading(true);
    setError(null);
    if (proposal) clear();
    try {
      const res = await (doFetch ?? globalThis.fetch)("/api/adjust", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ paperId, graph: state.graph, instruction }),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok) {
        setError(typeof data?.error === "string" ? data.error : `Request failed (${res.status})`);
        return;
      }
      const ops: Override[] = data.ops;
      const note: string = typeof data.note === "string" ? data.note : "";
      let changed: string[];
      try {
        changed = previewOps(state, ops).changed;
      } catch (e) {
        setError(e instanceof Error ? e.message : "Claude's change can't be applied");
        return;
      }
      setProposal({ ops, note });
      onPreview(changed);
    } catch {
      setError("Couldn't reach Claude. Check your connection and try again.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="adjust-panel">
      <h2>Ask Claude to adjust</h2>
      <label>
        Instruction
        <textarea
          value={instruction}
          maxLength={INSTRUCTION_MAX}
          onChange={(e) => setInstruction(e.target.value)}
        />
      </label>
      <span>{`${instruction.length} / ${INSTRUCTION_MAX}`}</span>
      <button type="button" disabled={loading || instruction.trim() === ""} onClick={ask}>
        Ask Claude
      </button>
      {loading && <p>Asking Claude…</p>}
      {error && <p role="alert">{error}</p>}
      {proposal && (
        <div className="adjust-proposal">
          {proposal.note && <p>{proposal.note}</p>}
          <OverrideLog overrides={proposal.ops} />
          <button
            type="button"
            onClick={() => {
              onAccept(proposal.ops);
              setInstruction("");
              clear();
            }}
          >
            Accept
          </button>
          <button type="button" onClick={clear}>
            Reject
          </button>
        </div>
      )}
    </section>
  );
}
