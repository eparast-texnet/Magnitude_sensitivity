import { describe, expect, it } from "vitest";
import { ROUTES, errorText } from "./api";
import { UNREACHABLE } from "../deterministic/dom";

describe("errorText", () => {
  it("replaces a browser network failure with the how-to-start text", () => {
    expect(errorText(new TypeError("Failed to fetch"), "start it")).toBe("start it");
    expect(errorText(new TypeError("NetworkError when attempting to fetch resource."), "start it")).toBe("start it");
  });
  it("passes a server error message through", () => {
    expect(errorText(new Error("Vp must be a number"), "start it")).toBe("Vp must be a number");
    expect(errorText("plain", "start it")).toBe("plain");
  });
  it("tells the user to start the package, not the old Spyder script", () => {
    expect(UNREACHABLE).toContain("python -m magnitude_sensitivity");
    expect(UNREACHABLE).not.toContain("Spyder");
    expect(UNREACHABLE).not.toContain("v9_web.py");
  });
});

describe("ROUTES", () => {
  it("are all relative to the page, so the tool works under a path prefix", () => {
    const all = [
      ROUTES.health, ...Object.values(ROUTES.deterministic), ...Object.values(ROUTES.arrayDesign),
    ];
    expect(all).toHaveLength(11);
    for (const route of all) {
      expect(route.startsWith("api/")).toBe(true);
      expect(route).not.toMatch(/^\/|:\/\//);
    }
  });
});
