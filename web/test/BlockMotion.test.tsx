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
