// @vitest-environment jsdom
import { describe, expect, it } from "vitest";

import { renderState } from "../src/render";
import { renderTower, towerView, verdictFor } from "../src/tower";
import { namedClaim, RESPONSE, uncitedClaim } from "./fixtures";

describe("towerView", () => {
  it("matches the server's scores with nothing pulled", () => {
    for (const c of RESPONSE.claims) {
      const v = towerView(c, new Set());
      expect(v.claim.verdict).toBe(c.verdict);
      expect(v.claim.score).toBeCloseTo(c.score!);
      expect(v.whatIf).toBeNull();
    }
  });

  it("pulling the source a claim rests on makes it fall", () => {
    const v = towerView(namedClaim(), new Set(["c1n1"]));
    expect(v.claim.state).toBe("fallen");
    expect(v.sources[0]).toMatchObject({ id: "c1n1", pulled: true, role: "central", origin: "named" });
    expect(v.whatIf).toBe("If Smith 2020 fell, this claim would go from supported to unsupported.");
  });

  it("a claim backed by one found paper falls if that paper falls", () => {
    const v = towerView(uncitedClaim(), new Set(["c2f1"]));
    expect(v.claim.verdict).toBe("unsupported");
    expect(v.whatIf).toBe("If Lee 2021 fell, this claim would go from shaky to unsupported.");
  });

  it("pulling the paper that already contradicts it changes nothing", () => {
    expect(towerView(uncitedClaim(), new Set(["c2f2"])).whatIf).toBe("If Kim 2019 fell, this claim would still be shaky.");
  });

  it("lists several pulls", () => {
    expect(towerView(uncitedClaim(), new Set(["c2f1", "c2f2"])).whatIf)
      .toBe("If Lee 2021 and Kim 2019 all fell, this claim would go from shaky to unsupported.");
  });

  it("ignores pulled ids that aren't this claim's sources", () => {
    expect(towerView(namedClaim(), new Set(["nope"])).claim.state).toBe("stable");
  });

  it("maps states to verdicts like the server", () => {
    expect(["stable", "wobbling", "fallen", "floating", "unscored"].map((s) => verdictFor(s as never)))
      .toEqual(["supported", "shaky", "unsupported", "unverified", "unverified"]);
  });
});

describe("renderTower", () => {
  it("draws the claim over its sources and pulls on click", () => {
    const host = document.createElement("div");
    const pulled = new Set<string>();
    const claim = namedClaim();
    const draw = (prev?: Parameters<typeof renderTower>[4]) => {
      const v = renderTower(host, claim, pulled, (id) => {
        if (pulled.has(id)) pulled.delete(id);
        else pulled.add(id);
        draw(v.claim.state);
      }, prev);
    };
    draw();
    const top = () => host.querySelector(".claim-block")!;
    expect(top().classList.contains("state-stable")).toBe(true);
    expect(top().querySelector(".block-score")?.textContent).toBe("100%");

    (host.querySelector("[data-source-id=c1n1]") as HTMLButtonElement).click();
    expect(top().classList.contains("state-fallen")).toBe(true);
    expect(top().classList.contains("falling")).toBe(true);
    expect(host.querySelector("[data-source-id=c1n1]")?.getAttribute("aria-pressed")).toBe("true");
    expect(host.querySelector(".what-if")?.textContent).toContain("would go from supported to unsupported");
    expect(host.querySelector(".what-if")?.classList.contains("changed")).toBe(true);

    (host.querySelector("[data-source-id=c1n1]") as HTMLButtonElement).click();
    expect(top().classList.contains("state-stable")).toBe(true);
    expect(host.querySelector(".what-if")?.textContent).toBe("Pull out a source to see what happens if it fails.");
    expect(host.querySelector(".tower .tower-base")).not.toBeNull();
  });

  it("is mounted in every claim card by the side panel", () => {
    const root = document.createElement("main");
    const mounted: string[] = [];
    renderState(root, { status: "done", text: "x", tabId: 1, runId: 1, result: RESPONSE }, {
      mountTower: (host, c) => {
        mounted.push(c.id);
        renderTower(host, c, new Set(), () => {});
      },
    });
    expect(mounted).toEqual(["c1", "c2"]);
    expect(root.querySelectorAll(".tower .claim-block")).toHaveLength(2);
  });
});
