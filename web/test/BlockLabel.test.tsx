import { render } from "@testing-library/react";
import { expect, test } from "vitest";
import type { GraphNode } from "@topple/core";
import Block from "../components/Block";

function draw(node: GraphNode, w = 72, state: "fallen" | "stable" = "fallen") {
  render(
    <svg>
      <Block
        box={{ id: node.id, layer: node.layer, x: 100, y: 50, w, h: 44 }}
        node={node}
        result={{ score: state === "fallen" ? 0 : 1, state }}
        selected={false}
        dimmed={false}
        highlighted={false}
        onSelect={() => {}}
        onPull={() => {}}
        onHover={() => {}}
      />
    </svg>,
  );
  return {
    label: document.querySelector("text[data-label]")!,
    lines: [...document.querySelectorAll("text[data-label] tspan")],
    dots: [...document.querySelectorAll("[data-cut] circle")],
    clipRight: [...document.querySelectorAll("clipPath rect")].map((r) => Number(r.getAttribute("x")) + Number(r.getAttribute("width"))),
  };
}

const cite = (label: string): GraphNode => ({ id: "c", layer: "citation", label, status: "retracted" });

test("the cut-off dots never sit on top of the label", () => {
  const { dots, clipRight } = draw({ id: "k", layer: "claim", text: "A long claim about microbes", kind: "cited" });
  const dotsLeft = Number(dots[0].getAttribute("cx")) - Number(dots[0].getAttribute("r"));
  expect(clipRight[0]).toBeLessThanOrEqual(dotsLeft - 1);
});

test("an author and year too wide for a block go on two lines, both shown whole", () => {
  const { label, lines, dots } = draw(cite("Poore 2020"));
  expect(label.textContent).toBe("Poore 2020");
  expect(lines.map((l) => l.textContent)).toEqual(["Poore ", "2020"]);
  expect(Number(lines[1].getAttribute("y"))).toBeGreaterThan(Number(lines[0].getAttribute("y")));
  expect(dots).toHaveLength(0);
});

test("a long author name is cut on its own line and keeps the year", () => {
  const { lines, dots, clipRight } = draw(cite("García-Castillo 2016"));
  expect(lines[1].textContent).toBe("2016");
  expect(dots).toHaveLength(3);
  expect(clipRight).toHaveLength(2);
  expect(clipRight[1]).toBeGreaterThan(clipRight[0]); // the year line is not shortened for the dots
});

test("a label that fits, or is not an author and year, stays on one line", () => {
  expect(draw(cite("Poore 2020"), 160).lines).toHaveLength(0);
  document.body.innerHTML = "";
  expect(draw(cite("UCSC Xena. http://xena.ucsc.edu")).lines).toHaveLength(0);
});
