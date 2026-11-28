import { describe, expect, test } from "vitest";
import { motionFor } from "../lib/motion";

const wob = (score: number) => ({ score, state: "wobbling" as const });
const ZERO = { rotateAmplitude: 0, periodMs: 0, slideX: 0, fall: false };

describe("motionFor", () => {
  test("amplitude is 0 at the stable edge, 4 at the wobble floor, ~2 midway", () => {
    expect(motionFor(wob(0.75), false).rotateAmplitude).toBe(0);
    expect(motionFor(wob(0.4), false).rotateAmplitude).toBeCloseTo(4);
    expect(motionFor(wob(0.575), false).rotateAmplitude).toBeCloseTo(2);
    expect(motionFor(wob(0.575), false).periodMs).toBe(900);
  });

  test("stable blocks do not move", () => {
    expect(motionFor({ score: 0.9, state: "stable" }, false)).toEqual(ZERO);
  });

  test("fallen claim falls", () => {
    expect(motionFor({ score: 0.1, state: "fallen" }, false, { layer: "claim" })).toEqual({ ...ZERO, fall: true });
  });

  test("pulled citation slides 0.6 of its width and does not fall", () => {
    const m = motionFor({ score: 0, state: "fallen" }, true, { layer: "citation", width: 100 });
    expect(m.slideX).toBeCloseTo(60);
    expect(m.fall).toBe(false);
  });

  test("fallen citation slides instead of falling", () => {
    const m = motionFor({ score: 0.1, state: "fallen" }, false, { layer: "citation", width: 80 });
    expect(m.slideX).toBeCloseTo(48);
    expect(m.fall).toBe(false);
  });

  test("unscored states are still", () => {
    expect(motionFor({ score: null, state: "unscored" }, false, { layer: "claim" })).toEqual(ZERO);
    expect(motionFor({ score: null, state: "excluded" }, false)).toEqual(ZERO);
  });

  test("reduced motion zeroes everything", () => {
    expect(motionFor({ score: 0.1, state: "fallen" }, true, { layer: "citation", width: 100, reducedMotion: true })).toEqual(ZERO);
    expect(motionFor(wob(0.5), false, { reducedMotion: true })).toEqual(ZERO);
  });
});
