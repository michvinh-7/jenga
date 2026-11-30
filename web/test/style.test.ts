import { expect, test } from "vitest";
import { stateStyle } from "../lib/style";

test("styles (dark)", () => {
  expect(stateStyle("fallen", undefined, "dark").fill).toBe("#ef6a5e");
  expect(stateStyle("stable", undefined, "dark").fill).toBe("#5fbf8a");
  expect(stateStyle("wobbling", undefined, "dark").fill).toBe("#e0b023");
  expect(stateStyle("unresolved", undefined, "dark").pattern).toBe("hatch");
  expect(stateStyle("unscored", undefined, "dark")).toEqual({ fill: "#a3acbc", stripe: "#8b95a8", pattern: "hatch", outline: false, opacity: 1 });
  expect(stateStyle("floating", undefined, "dark")).toEqual({ fill: "#a3acbc", stripe: "#8b95a8", pattern: "hatch", outline: true, opacity: 1 });
  expect(stateStyle("stable", "own_data", "dark").fill).toBe("#8ea3c4");
  expect(stateStyle("excluded", undefined, "dark").opacity).toBe(0.35);
});

test("styles (light)", () => {
  expect(stateStyle("fallen", undefined, "light").fill).toBe("#e5594f");
  expect(stateStyle("stable", undefined, "light").fill).toBe("#4fae7b");
  expect(stateStyle("wobbling", undefined, "light").fill).toBe("#e0b023");
  expect(stateStyle("unscored", undefined, "light")).toEqual({ fill: "#b4bccb", stripe: "#9aa4b6", pattern: "hatch", outline: false, opacity: 1 });
  expect(stateStyle("stable", "own_data", "light").fill).toBe("#8ea3c4");
});

test("own_data is one colour in every state, dimmed only when excluded", () => {
  for (const s of ["stable", "wobbling", "fallen", "unscored", "floating", "unresolved"] as const) {
    expect(stateStyle(s, "own_data", "dark")).toEqual({ fill: "#8ea3c4", pattern: "none", outline: false, opacity: 1 });
  }
  expect(stateStyle("excluded", "own_data", "dark")).toEqual({ fill: "#8ea3c4", pattern: "none", outline: false, opacity: 0.35 });
});
