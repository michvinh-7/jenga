import { STABLE_MIN, WOBBLE_MIN, type BlockResult, type Layer } from "@topple/core";
import { BLOCK_H } from "./layout";

export interface Motion {
  rotateAmplitude: number;
  periodMs: number;
  /** Downward slide in px (citations only); layout reserves SLIDE_BAND below each citation row for it. */
  slideY: number;
  fall: boolean;
}

export interface MotionOpts {
  layer?: Layer;
  width?: number;
  reducedMotion?: boolean;
}

const STILL: Motion = { rotateAmplitude: 0, periodMs: 0, slideY: 0, fall: false };
const MAX_DEGREES = 4;
const WOBBLE_PERIOD_MS = 900;
export const SLIDE_DOWN = BLOCK_H * 0.5;

/** Pure: how a block should move. Citations slide partly out (down) instead of tipping; claims and conclusions tip when fallen. */
export function motionFor(result: BlockResult, pulled: boolean, opts: MotionOpts = {}): Motion {
  if (opts.reducedMotion) return { ...STILL };
  const fallen = result.state === "fallen";
  if (opts.layer === "citation" && (pulled || fallen)) return { ...STILL, slideY: SLIDE_DOWN };
  if (fallen) return { ...STILL, fall: opts.layer !== "citation" };
  if (result.state === "wobbling" && result.score !== null) {
    const raw = (MAX_DEGREES * (STABLE_MIN - result.score)) / (STABLE_MIN - WOBBLE_MIN);
    return { ...STILL, rotateAmplitude: Math.min(MAX_DEGREES, Math.max(0, raw)), periodMs: WOBBLE_PERIOD_MS };
  }
  return { ...STILL };
}
