import type { GraphNode } from "@topple/core";

/** The one display-name rule: label, else text, else id. */
export function displayName(node: GraphNode | undefined, id: string = node?.id ?? ""): string {
  return node?.label ?? node?.text ?? id;
}
