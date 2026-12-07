import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { BUNDLED_FONTS, fontFaceCss } from "./fonts";

describe("bundled fonts", () => {
  it("are distinct faces (family + weight), each from a file in the bundle", () => {
    const faces = BUNDLED_FONTS.map((f) => `${f.family}/${f.descriptors.weight ?? ""}`);
    expect(new Set(faces).size).toBe(faces.length);
    for (const f of BUNDLED_FONTS) expect(f.src).toMatch(/^data:font\/ttf;base64,/);
  });

  it("pin League Gothic's narrow widths as families of their own (the schema has no width)", () => {
    const stretch = Object.fromEntries(BUNDLED_FONTS.map((f) => [f.family, f.descriptors.stretch]));
    expect(stretch["League Gothic Condensed"]).toBe("75%");
    expect(stretch["League Gothic Semi Condensed"]).toBe("87.5%");
  });

  it("serve the condensed serif at any weight from its one face (no faux bold)", () => {
    const serif = BUNDLED_FONTS.find((f) => f.family === "Noto Serif Display Condensed");
    expect(serif?.descriptors.weight).toBe("100 900");
  });

  it("stand in for the Mac families templates name, so text sets the same off a Mac", () => {
    const families = new Set(BUNDLED_FONTS.map((f) => f.family));
    const named = ["Arial", "Georgia", "Times New Roman", "Courier New", "Impact", "Arial Black"];
    const looks = ["Arial Narrow", "Snell Roundhand", "Chalkboard SE", "Gill Sans", "Trebuchet MS"];
    for (const name of [...named, ...looks, "Marker Felt", "Avenir Next"]) {
      expect(families.has(name)).toBe(true);
    }
  });

  it("write a family's faces as CSS with the descriptors the document registers", () => {
    const impact = fontFaceCss("Impact");
    const anton = BUNDLED_FONTS.find((f) => f.family === "Impact")!.src;
    expect(impact).toBe(`@font-face{font-family:"Impact";src:url("${anton}");font-weight:100 900;size-adjust:94.3%}`);
    expect(fontFaceCss("League Gothic Condensed")).toContain(";font-stretch:75%}");
    expect(fontFaceCss("Times New Roman").match(/@font-face/g)).toHaveLength(2); // Regular and Bold
    expect(fontFaceCss("Helvetica")).toBe(""); // not bundled: nothing to embed
  });

  it("cover every font a template names (else a render off this Mac falls back to Noto Sans)", () => {
    const dir = join(__dirname, "../../../../templates");
    const bundled = new Set(BUNDLED_FONTS.map((f) => f.family));
    for (const file of readdirSync(dir).filter((f) => f.endsWith(".json"))) {
      const doc = JSON.parse(readFileSync(join(dir, file), "utf-8")) as {
        layers: { type: string; style?: { fontFamily: string } }[];
      };
      for (const layer of doc.layers) {
        if (layer.type === "text") expect(bundled, `${file}`).toContain(layer.style?.fontFamily);
      }
    }
  });
});
