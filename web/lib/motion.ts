import { STABLE_MIN, WOBBLE_MIN, type BlockResult, type Layer } from "@jenga/core";

export interface Motion {
  rotateAmplitude: number;
  periodMs: number;
  slideX: number;
  fall: boolean;
}

export interface MotionOpts {
  layer?: Layer;
  width?: number;
  reducedMotion?: boolean;
}

const STILL: Motion = { rotateAmplitude: 0, periodMs: 0, slideX: 0, fall: false };
const MAX_DEGREES = 4;
const WOBBLE_PERIOD_MS = 900;
const SLIDE_FRACTION = 0.6;

/** Pure: how a block should move. Citations slide out instead of tipping; claims and conclusions tip when fallen. */
export function motionFor(result: BlockResult, pulled: boolean, opts: MotionOpts = {}): Motion {
  if (opts.reducedMotion) return { ...STILL };
  const fallen = result.state === "fallen";
  if (opts.layer === "citation" && (pulled || fallen)) return { ...STILL, slideX: SLIDE_FRACTION * (opts.width ?? 0) };
  if (fallen) return { ...STILL, fall: opts.layer !== "citation" };
  if (result.state === "wobbling" && result.score !== null) {
    const raw = (MAX_DEGREES * (STABLE_MIN - result.score)) / (STABLE_MIN - WOBBLE_MIN);
    return { ...STILL, rotateAmplitude: Math.min(MAX_DEGREES, Math.max(0, raw)), periodMs: WOBBLE_PERIOD_MS };
  }
  return { ...STILL };
}
