import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { render, screen } from "@testing-library/react";
import { expect, test } from "vitest";
import HeroNumbers from "../components/HeroNumbers";
import TrustPage, { TrustView } from "../app/trust/page";
import { loadEvalSummary, parseEvalSummary } from "../lib/evalSummary";

const valid = {
  date: "2026-12-02",
  measures: [
    { id: "retraction_recall", label: "Retractions caught", numerator: 197, denominator: 197, how: "From Crossref records." },
    { id: "clean_flagged", label: "Clean wrongly flagged", numerator: 0, denominator: 228, strict: { numerator: 1, denominator: 228 }, how: "Matched controls." },
  ],
  limits: ["Only Crossref records."],
};

test("a valid summary parses; anything wrong is ignored", () => {
  expect(parseEvalSummary(valid)?.measures).toHaveLength(2);
  expect(parseEvalSummary(null)).toBeNull();
  expect(parseEvalSummary({ ...valid, date: "yesterday" })).toBeNull();
  expect(parseEvalSummary({ ...valid, measures: [] })).toBeNull();
  expect(parseEvalSummary({ ...valid, measures: [{ ...valid.measures[0], numerator: 198 }] })).toBeNull(); // above its denominator
  expect(parseEvalSummary({ ...valid, measures: [{ ...valid.measures[0], denominator: 0 }] })).toBeNull();
  expect(parseEvalSummary({ ...valid, measures: [{ ...valid.measures[0], how: "" }] })).toBeNull();
  expect(parseEvalSummary({ ...valid, measures: [{ ...valid.measures[1], strict: { numerator: 5, denominator: 2 } }] })).toBeNull();
  expect(parseEvalSummary({ ...valid, limits: [1] })).toBeNull();
});

test("a missing or corrupt file is null, not a crash", () => {
  const dir = mkdtempSync(join(tmpdir(), "topple-eval-"));
  expect(loadEvalSummary(join(dir, "nope.json"))).toBeNull();
  writeFileSync(join(dir, "bad.json"), "{not json");
  expect(loadEvalSummary(join(dir, "bad.json"))).toBeNull();
  writeFileSync(join(dir, "ok.json"), JSON.stringify(valid));
  expect(loadEvalSummary(join(dir, "ok.json"))?.date).toBe("2026-12-02");
});

test("no summary: no tiles at all", () => {
  const { container } = render(<HeroNumbers summary={null} />);
  expect(container).toBeEmptyDOMElement();
});

test("tiles show only the measures present, with their figures and the date", () => {
  render(<HeroNumbers summary={parseEvalSummary(valid)} />);
  expect(screen.getByText("Retractions caught")).toBeInTheDocument();
  expect(screen.getByText("Clean wrongly flagged")).toBeInTheDocument();
  expect(screen.queryByText(/Made-up/)).toBeNull(); // not in the file, so no tile
  expect(screen.getByText(/Measured 2026-12-02/)).toBeInTheDocument();
});

test("the shipped summary is valid and its limits are stated", () => {
  const s = loadEvalSummary();
  expect(s).not.toBeNull();
  expect(s!.limits.join(" ")).toMatch(/Crossref/);
});

test("trust page: reads well with the shipped numbers, and says what is not measured", () => {
  render(<TrustPage />);
  expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(/trust/i);
  expect(screen.getByText(/never changes? a score|never changes a score/i)).toBeInTheDocument();
  expect(screen.getByText("Retractions caught")).toBeInTheDocument();
  expect(screen.getByText(/not measured yet/)).toBeInTheDocument();
});

test("trust page without a summary shows no results table and no numbers", () => {
  render(<TrustView summary={null} />);
  expect(screen.queryByRole("table")).toBeNull();
  expect(screen.queryByText(/Measured results/)).toBeNull();
  expect(screen.getByText(/What Claude does, and never does/)).toBeInTheDocument();
});
