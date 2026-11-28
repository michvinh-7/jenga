import { expect, test } from "vitest";
import { stateStyle } from "../lib/style";

test("styles", () => {
  expect(stateStyle("fallen").fill).toBe("#d64541");
  expect(stateStyle("stable").fill).toBe("#2e9d5b");
  expect(stateStyle("wobbling").fill).toBe("#e0b023");
  expect(stateStyle("unresolved").pattern).toBe("hatch");
  expect(stateStyle("unscored")).toEqual({ fill: "#9aa0a6", pattern: "hatch", outline: false, opacity: 1 });
  expect(stateStyle("floating")).toEqual({ fill: "#9aa0a6", pattern: "hatch", outline: true, opacity: 1 });
  expect(stateStyle("stable", "own_data").fill).toBe("#5b6b7f");
  expect(stateStyle("excluded").opacity).toBe(0.35);
});

test("own_data is slate in every state, dimmed only when excluded", () => {
  for (const s of ["stable", "wobbling", "fallen", "unscored", "floating", "unresolved"] as const) {
    expect(stateStyle(s, "own_data")).toEqual({ fill: "#5b6b7f", pattern: "none", outline: false, opacity: 1 });
  }
  expect(stateStyle("excluded", "own_data")).toEqual({ fill: "#5b6b7f", pattern: "none", outline: false, opacity: 0.35 });
});
