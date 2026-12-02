import { existsSync } from "node:fs";
import { join } from "node:path";
import { render, screen } from "@testing-library/react";
import { expect, test } from "vitest";
import LivePage from "../app/live/page";
import Home from "../app/page";
import { SHOTS } from "../components/LiveShowcase";
import SiteHeader from "../components/SiteHeader";
import { LIVE_CREDIT, LIVE_DECK_URL } from "../lib/site";

test("the page explains the three steps and the four verdicts in the extension's own words", () => {
  render(<LivePage />);
  expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(/Topple Live/);
  for (const s of ["Select text", "Right-click, or press the shortcut", "Read the side panel"]) {
    expect(screen.getByRole("heading", { name: s })).toBeInTheDocument();
  }
  for (const v of ["Supported", "Shaky", "Unsupported", "Couldn't verify"]) expect(screen.getAllByText(v).length).toBeGreaterThan(0);
  expect(screen.getByRole("heading", { name: "The number check" })).toBeInTheDocument();
});

test("every screenshot has alt text and the file exists", () => {
  render(<LivePage />);
  expect(SHOTS.length).toBeGreaterThanOrEqual(4);
  for (const s of SHOTS) {
    expect(s.alt.length).toBeGreaterThan(20);
    expect(existsSync(join(process.cwd(), "public", s.src))).toBe(true);
  }
  for (const img of document.querySelectorAll("main img")) expect(img.getAttribute("alt")).toBeTruthy();
});

test("the screenshots are labelled as the sample, not a live check", () => {
  render(<LivePage />);
  expect(screen.getByRole("note")).toHaveTextContent(/invented to show the layout.*not a live check/);
});

test("credits Kishan and links the deck, which exists", () => {
  render(<LivePage />);
  expect(screen.getByText(new RegExp(LIVE_CREDIT.name))).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /pitch deck/i })).toHaveAttribute("href", LIVE_DECK_URL);
  expect(existsSync(join(process.cwd(), "public", LIVE_DECK_URL))).toBe(true);
});

test("install steps say it is not on the Web Store and how to load it", () => {
  render(<LivePage />);
  expect(screen.getByText(/isn.t on the Chrome Web Store yet/)).toBeInTheDocument();
  expect(screen.getByText("extension/dist")).toBeInTheDocument();
});

test("no accuracy figure appears on the page", () => {
  const { container } = render(<LivePage />);
  expect((container.textContent ?? "").match(/\d+(\.\d+)?\s?% (accurate|accuracy)/i)).toBeNull();
});

test("the header and the home page link to /live", async () => {
  render(<SiteHeader />);
  expect(screen.getByRole("link", { name: "Topple Live" })).toHaveAttribute("href", "/live");
  const { container } = render(await Home());
  expect(container.querySelector('main a[href="/live"]')).not.toBeNull();
});
