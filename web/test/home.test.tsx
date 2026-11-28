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
