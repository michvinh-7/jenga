import { afterEach, expect, test } from "vitest";
import { render, screen } from "@testing-library/react";
import Home from "../app/page";

const original = process.env.NEXT_PUBLIC_API_URL;
afterEach(() => {
  if (original === undefined) delete process.env.NEXT_PUBLIC_API_URL;
  else process.env.NEXT_PUBLIC_API_URL = original;
});

test("demo-only mode hides uploads and explains why", async () => {
  delete process.env.NEXT_PUBLIC_API_URL;
  render(await Home());
  expect(screen.getByText(/Uploads open when the pipeline is live/)).toBeInTheDocument();
  expect(screen.queryByLabelText(/DOI/)).toBeNull();
});

test("footer states what scores test", async () => {
  render(await Home());
  expect(
    screen.getByText("Scores test the paper's sources, not its own experiments."),
  ).toBeInTheDocument();
});

test("home shows the two-part headline, the tally caption and all five legend states", async () => {
  render(await Home());
  expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Read the paper.Check the foundation.");
  expect(screen.getByText(/^60 sources, 2 retracted/)).toBeInTheDocument();
  for (const s of ["Holds", "Wobbling", "Fallen or retracted", "Not found", "The paper's own data"]) {
    expect(screen.getByText(s)).toBeInTheDocument();
  }
  expect(screen.getByText(/Hover to see what holds a block/)).toBeInTheDocument();
});

test("the Your paper tab is a link to #check and the upload section carries that id", async () => {
  const { container } = render(await Home());
  expect(screen.getByRole("link", { name: "Your paper" })).toHaveAttribute("href", "#check");
  expect(screen.getByRole("link", { name: "Example paper" })).toHaveAttribute("aria-current", "true");
  expect(container.querySelector("section#check")).not.toBeNull();
  expect(screen.queryByText(/Paper with a/)).toBeNull();
});

test("Watch the demo is absent while no demo video URL is set", async () => {
  render(await Home());
  expect(screen.queryByText(/Watch the demo/)).toBeNull();
  expect(screen.getByRole("link", { name: "Check your paper" })).toHaveAttribute("href", "#check");
});
