import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test, vi } from "vitest";
import SettingsForm from "../components/SettingsForm";

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  vi.unstubAllGlobals();
});

test("by default the site's own key is selected and no key fields show", async () => {
  render(<SettingsForm apiUrl="https://api.test" />);
  expect(await screen.findByRole("radio", { name: /The site's own key/ })).toBeChecked();
  expect(screen.queryByLabelText("API key")).toBeNull();
  expect(screen.queryByRole("button", { name: "Test connection" })).toBeNull();
});

test("choosing Gemini reveals key, models, spend limits and the test button; saving keeps the key out of localStorage", async () => {
  const user = userEvent.setup();
  render(<SettingsForm apiUrl="https://api.test" />);
  await user.click(await screen.findByRole("radio", { name: /Google Gemini/ }));
  await user.type(screen.getByLabelText("API key"), "AIzaSy-example-0123456789");
  await user.type(screen.getByLabelText("Grading the evidence"), "gemini-3.5-flash");
  await user.type(screen.getByLabelText(/Most one check may spend/), "0.5");
  expect(screen.getByRole("button", { name: "Test connection" })).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Save settings" }));
  expect(screen.getByText("Saved on this device.")).toBeInTheDocument();
  expect(localStorage.getItem("topple.settings")).toContain("gemini-3.5-flash");
  expect(localStorage.getItem("topple.settings")).not.toContain("AIzaSy");
  expect(sessionStorage.getItem("topple.settings.key")).toBe("AIzaSy-example-0123456789");
});

test("a bad value blocks saving and says why", async () => {
  const user = userEvent.setup();
  render(<SettingsForm apiUrl="https://api.test" />);
  await user.click(await screen.findByRole("radio", { name: /Anthropic/ }));
  await user.type(screen.getByLabelText("API key"), "sk-ant-0123456789");
  await user.type(screen.getByLabelText(/Most one check may spend/), "500");
  await user.click(screen.getByRole("button", { name: "Save settings" }));
  expect(screen.getByRole("alert")).toHaveTextContent(/Spend limit/);
  expect(localStorage.getItem("topple.settings")).toBeNull();
});

test("Test connection shows the provider's answer", async () => {
  const user = userEvent.setup();
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ ok: false, message: "Gemini answered HTTP 401" }), { status: 200 })));
  render(<SettingsForm apiUrl="https://api.test" />);
  await user.click(await screen.findByRole("radio", { name: /Google Gemini/ }));
  await user.type(screen.getByLabelText("API key"), "AIzaSy-example-0123456789");
  await user.click(screen.getByRole("button", { name: "Test connection" }));
  expect(await screen.findByText("Gemini answered HTTP 401")).toBeInTheDocument();
});

test("Forget my settings clears everything", async () => {
  const user = userEvent.setup();
  render(<SettingsForm apiUrl={null} />);
  await user.click(await screen.findByRole("radio", { name: /Anthropic/ }));
  await user.type(screen.getByLabelText("API key"), "sk-ant-0123456789");
  await user.click(screen.getByRole("button", { name: "Save settings" }));
  await user.click(screen.getByRole("button", { name: "Forget my settings" }));
  expect(localStorage.getItem("topple.settings")).toBeNull();
  expect(sessionStorage.getItem("topple.settings.key")).toBeNull();
  expect(screen.getByRole("radio", { name: /The site's own key/ })).toBeChecked();
});
