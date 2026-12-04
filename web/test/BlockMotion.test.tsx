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
  expect(document.querySelector("text[data-glyph]")?.textContent).toBe("✕");
  expect(g.querySelector("g")?.style.opacity).not.toBe("0.6");
});

test("unresolved shows an aria-hidden question mark", () => {
  renderBlock("unresolved");
  expect(document.querySelector("text[data-glyph]")?.textContent).toBe("?");
});

test("a long name is truncated clear of the status glyph", () => {
  const node = { ...demo.nodes.find((n) => n.layer === "claim")!, label: "A".repeat(80) };
  const w = 120;
  const render1 = (state: "fallen" | "stable") =>
    render(
      <svg>
        <Block
          box={{ id: node.id, layer: "claim", x: 0, y: 0, w, h: 44 }}
          node={node}
          result={{ score: 0.1, state }}
          selected={false}
          dimmed={false}
          highlighted={false}
          onSelect={() => {}}
          onPull={() => {}}
          onHover={() => {}}
        />
      </svg>,
    );
  const { unmount } = render1("fallen");
  // The whole name is the text; a clip rect keeps it clear of the glyph (it ends at least 16px before the right padding).
  const name = document.querySelector("g[data-id] text[data-label]")!;
  expect(name.textContent).toMatch(/^AAA/);
  const clip = document.querySelector("clipPath rect")!;
  expect(Number(clip.getAttribute("x")) + Number(clip.getAttribute("width"))).toBeLessThanOrEqual(w - 8 - 10);
  expect(document.querySelector("[data-cut]")).not.toBeNull(); // a "…" cue, drawn as dots so it is not text
  unmount();
  render1("stable");
  const wide = document.querySelector("clipPath rect")!;
  expect(Number(wide.getAttribute("width"))).toBeGreaterThan(Number(clip.getAttribute("width")));
});

test("stable shows no status glyph", () => {
  renderBlock("stable");
  expect(document.querySelector("text[data-glyph]")).toBeNull();
});

// The label is clipped, but its full width still counts toward the group's bounding box, so pivoting on
// that box swings a long-named block far out of its slot.
test("a tipping block pivots on its own centre, however long its label is", () => {
  const node = { ...demo.nodes.find((n) => n.layer === "claim")!, text: "A long claim ".repeat(20) };
  render(
    <svg>
      <Block
        box={{ id: node.id, layer: "claim", x: 300, y: 100, w: 160, h: 44 }}
        node={node}
        result={{ score: 0, state: "fallen" }}
        selected={false}
        dimmed={false}
        highlighted={false}
        onSelect={() => {}}
        onPull={() => {}}
        onHover={() => {}}
      />
    </svg>,
  );
  const tipping = screen.getByRole("button").querySelector<SVGGElement>("g[data-slide]")!;
  expect(tipping.style.transformBox).toBe("view-box");
  expect(tipping.style.transformOrigin).toMatch(/^380px 122px/);
});
