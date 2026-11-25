import { describe, expect, it } from "vitest";
import { BUNDLED_FONTS } from "./fonts";

describe("bundled fonts", () => {
  it("are distinct families, each from a file in the bundle", () => {
    const families = BUNDLED_FONTS.map((f) => f.family);
    expect(new Set(families).size).toBe(families.length);
    for (const f of BUNDLED_FONTS) expect(f.src).toMatch(/\.ttf/);
  });

  it("pin League Gothic's narrow widths as families of their own (the schema has no width)", () => {
    const stretch = Object.fromEntries(BUNDLED_FONTS.map((f) => [f.family, f.descriptors.stretch]));
    expect(stretch["League Gothic Condensed"]).toBe("75%");
    expect(stretch["League Gothic Semi Condensed"]).toBe("87.5%");
  });
});
