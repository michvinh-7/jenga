// Scoring constants; keep in sync with core/topple_core/constants.py.
import type { CitationStatus, Verdict } from "./types";

export const CONTEXT_DENT = 0.4;
export const STABLE_MIN = 0.75;
export const WOBBLE_MIN = 0.4;

// "unresolved" is unscored (null).
export const HEALTH: Record<CitationStatus, number | null> = {
  ok: 1.0,
  corrected: 0.7,
  concern: 0.5,
  retracted: 0.0,
  not_found: 0.0,
  unresolved: null,
};

// "cant_verify" is excluded from scoring (null).
export const GRADE: Record<Verdict, number | null> = {
  supported: 1.0,
  partly: 0.6,
  contradicted: 0.0,
  cant_verify: null,
};
