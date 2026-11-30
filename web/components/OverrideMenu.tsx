"use client";

import { useId, useState } from "react";
import { applyOverrides, type ClaimKind, type Override, type Role, type Verdict } from "@topple/core";
import type { TowerState } from "../lib/towerState";
import { displayName } from "../lib/names";

const KINDS: [ClaimKind, string][] = [
  ["cited", "Cited"],
  ["own_data", "Own data"],
  ["not_claim", "Not a claim"],
];

const VERDICTS: [Verdict, string][] = [
  ["supported", "Supported"],
  ["partly", "Partly"],
  ["contradicted", "Contradicted"],
  ["cant_verify", "Can't verify"],
];

export interface OverrideMenuProps {
  state: TowerState;
  id: string;
  onApply(ops: Override[]): void;
}

type Panel = "reclassify" | "exclude" | "pin" | "link" | null;

function PinForm({ id, onApply, done }: { id: string; onApply(ops: Override[]): void; done(): void }) {
  const uid = useId();
  const [score, setScore] = useState("");
  const [reason, setReason] = useState("");
  const value = score.trim() === "" ? NaN : Number(score);
  const problem = !(value >= 0 && value <= 1)
    ? "Score must be between 0 and 1"
    : reason.trim() === ""
      ? "A reason is required"
      : null;
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (problem) return;
        onApply([{ op: "pin", by: "user", node: id, value, reason: reason.trim() }]);
        done();
      }}
    >
      <label htmlFor={`${uid}-score`}>Score</label>
      <input
        id={`${uid}-score`}
        type="number"
        min={0}
        max={1}
        step={0.05}
        value={score}
        onChange={(e) => setScore(e.target.value)}
      />
      <label htmlFor={`${uid}-reason`}>Reason</label>
      <input id={`${uid}-reason`} type="text" value={reason} onChange={(e) => setReason(e.target.value)} />
      <button type="submit" disabled={problem !== null}>
        Pin
      </button>
      {problem && <p className="form-hint">{problem}</p>}
    </form>
  );
}

function LinkForm({ state, id, onApply, done }: OverrideMenuProps & { done(): void }) {
  const uid = useId();
  const applied = applyOverrides(state.graph).graph;
  const layer = applied.nodes.find((n) => n.id === id)?.layer;
  const [partner, setPartner] = useState("");
  const [role, setRole] = useState<Role>("central");
  const [verdict, setVerdict] = useState<Verdict | "">("");

  // Partners by this block's layer: a citation feeds claims; a claim is fed by citations and feeds
  // conclusions; a conclusion is fed by claims. Pairs that are already linked are left out.
  const options = applied.nodes.flatMap((n) => {
    let incoming: boolean;
    if (layer === "citation" && n.layer === "claim") incoming = false;
    else if (layer === "claim" && n.layer === "citation") incoming = true;
    else if (layer === "claim" && n.layer === "conclusion") incoming = false;
    else if (layer === "conclusion" && n.layer === "claim") incoming = true;
    else return [];
    const from = incoming ? n.id : id;
    const to = incoming ? id : n.id;
    if (applied.edges.some((e) => e.from === from && e.to === to)) return [];
    return [{ partnerId: n.id, label: displayName(n), from, to, fromCitation: incoming ? n.layer === "citation" : layer === "citation" }];
  });
  const chosen = options.find((o) => o.partnerId === partner);
  const needsVerdict = chosen?.fromCitation ?? false;
  const ready = chosen !== undefined && (!needsVerdict || verdict !== "");

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (!chosen || !ready) return;
        const op: Override = { op: "add_edge", by: "user", edge: [chosen.from, chosen.to], role };
        if (needsVerdict && verdict !== "") op.verdict = verdict;
        onApply([op]);
        done();
      }}
    >
      <label htmlFor={`${uid}-partner`}>Link to</label>
      <select id={`${uid}-partner`} value={partner} onChange={(e) => setPartner(e.target.value)}>
        <option value="">Choose a block</option>
        {options.map((o) => (
          <option key={o.partnerId} value={o.partnerId}>
            {o.label}
          </option>
        ))}
      </select>
      <label htmlFor={`${uid}-role`}>Role</label>
      <select id={`${uid}-role`} value={role} onChange={(e) => setRole(e.target.value as Role)}>
        <option value="central">Central</option>
        <option value="context">Context</option>
      </select>
      {needsVerdict && (
        <>
          <label htmlFor={`${uid}-verdict`}>Verdict</label>
          <select id={`${uid}-verdict`} value={verdict} onChange={(e) => setVerdict(e.target.value as Verdict | "")}>
            <option value="">Choose a verdict</option>
            {VERDICTS.map(([v, label]) => (
              <option key={v} value={v}>
                {label}
              </option>
            ))}
          </select>
        </>
      )}
      <button type="submit" disabled={!ready}>
        Add
      </button>
    </form>
  );
}

/** Block-level override options; edge rows use EdgeOverrides. Every op is built with by "user". */
export default function OverrideMenu({ state, id, onApply }: OverrideMenuProps) {
  const [panel, setPanel] = useState<Panel>(null);
  const node = applyOverrides(state.graph).graph.nodes.find((n) => n.id === id);
  if (!node) return null;
  const toggle = (p: Exclude<Panel, null>) => setPanel(panel === p ? null : p);
  const close = () => setPanel(null);
  return (
    <section className="override-menu">
      <h3>Change this block</h3>
      {node.layer === "claim" && (
        <div>
          <button type="button" onClick={() => toggle("reclassify")}>
            Reclassify
          </button>
          {panel === "reclassify" &&
            KINDS.filter(([k]) => k !== node.kind).map(([value, label]) => (
              <button
                key={value}
                type="button"
                onClick={() => {
                  onApply([{ op: "reclassify", by: "user", node: id, value }]);
                  close();
                }}
              >
                {label}
              </button>
            ))}
        </div>
      )}
      {!node.excluded && (
        <div>
          <button type="button" onClick={() => toggle("exclude")}>
            Exclude from scoring
          </button>
          {panel === "exclude" && (
            <p className="confirm">
              Exclude from scoring?{" "}
              <button
                type="button"
                onClick={() => {
                  onApply([{ op: "exclude", by: "user", node: id }]);
                  close();
                }}
              >
                Confirm
              </button>{" "}
              <button type="button" onClick={close}>
                Cancel
              </button>
            </p>
          )}
        </div>
      )}
      <button type="button" onClick={() => toggle("pin")}>
        Pin a score
      </button>
      {panel === "pin" && <PinForm id={id} onApply={onApply} done={close} />}
      <button type="button" onClick={() => toggle("link")}>
        Add link
      </button>
      {panel === "link" && <LinkForm state={state} id={id} onApply={onApply} done={close} />}
    </section>
  );
}
