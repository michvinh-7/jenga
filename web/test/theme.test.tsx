import { describe, it, expect, beforeEach, vi } from "vitest";
import { render, screen, act, renderHook } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ThemeToggle } from "../components/ThemeToggle";
import { THEME_STORAGE_KEY, useTheme } from "../lib/theme";

beforeEach(() => {
  document.documentElement.removeAttribute("data-theme");
  localStorage.clear();
  vi.restoreAllMocks();
});

describe("useTheme", () => {
  it("is dark when nothing sets data-theme", () => {
    const { result } = renderHook(() => useTheme());
    expect(result.current).toBe("dark");
  });

  it("follows data-theme changes", async () => {
    const { result } = renderHook(() => useTheme());
    await act(async () => {
      document.documentElement.setAttribute("data-theme", "light");
    });
    expect(result.current).toBe("light");
    await act(async () => {
      document.documentElement.setAttribute("data-theme", "dark");
    });
    expect(result.current).toBe("dark");
  });
});

describe("ThemeToggle", () => {
  it("defaults to dark and offers the light theme", () => {
    render(<ThemeToggle />);
    expect(
      screen.getByRole("button", { name: "Switch to light theme" }),
    ).toBeInTheDocument();
  });

  it("flips data-theme both ways and persists", async () => {
    const user = userEvent.setup();
    render(<ThemeToggle />);
    await user.click(screen.getByRole("button", { name: "Switch to light theme" }));
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe("light");
    await user.click(screen.getByRole("button", { name: "Switch to dark theme" }));
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe("dark");
  });

  it("still flips when localStorage throws", async () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    const user = userEvent.setup();
    render(<ThemeToggle />);
    await user.click(screen.getByRole("button", { name: "Switch to light theme" }));
    expect(document.documentElement.dataset.theme).toBe("light");
  });

  it("is at least 44px square", () => {
    render(<ThemeToggle />);
    const b = screen.getByRole("button");
    expect(b.className).toMatch(/\bsize-11\b/);
  });
});
