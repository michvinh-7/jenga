import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import Block from "../components/Block";
import { demo } from "./fixtures";

test("a fallen block stays clickable and opens its card", async () => {
  const onSelect = vi.fn();
  const node = demo.nodes.find((n) => n.layer === "claim")!;
  render(
    <svg>
      <Block
        box={{ id: node.id, layer: "claim", x: 0, y: 0, w: 120, h: 44 }}
        node={node}
        result={{ score: 0.1, state: "fallen" }}
        selected={false}
        dimmed={false}
        highlighted={false}
        onSelect={onSelect}
        onPull={() => {}}
        onHover={() => {}}
      />
    </svg>,
  );
  await userEvent.click(screen.getByRole("button"));
  expect(onSelect).toHaveBeenCalledWith(node.id);
});

function renderBlock(state: "fallen" | "unresolved" | "stable") {
  const node = demo.nodes.find((n) => n.layer === "claim")!;
  render(
    <svg>
      <Block
        box={{ id: node.id, layer: "claim", x: 0, y: 0, w: 160, h: 44 }}
        node={node}
        result={{ score: state === "fallen" ? 0.1 : null, state }}
        selected={false}
        dimmed={false}
        highlighted={false}
        onSelect={() => {}}
        onPull={() => {}}
        onHover={() => {}}
      />
    </svg>,
  );
}

test("fallen shows an aria-hidden cross, keeps its accessible name and does not fade", () => {
  renderBlock("fallen");
  const g = screen.getByRole("button");
  expect(g.getAttribute("aria-label")).toMatch(/ — fallen$/);
  expect(document.querySelector('text[aria-hidden="true"]')?.textContent).toBe("✕");
  expect(g.querySelector("g")?.style.opacity).not.toBe("0.6");
});

test("unresolved shows an aria-hidden question mark", () => {
  renderBlock("unresolved");
  expect(document.querySelector('text[aria-hidden="true"]')?.textContent).toBe("?");
});

test("stable shows no status glyph", () => {
  renderBlock("stable");
  expect(document.querySelector('text[aria-hidden="true"]')).toBeNull();
});
