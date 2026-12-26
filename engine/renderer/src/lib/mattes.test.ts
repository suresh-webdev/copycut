import { describe, expect, it } from "vitest";
import type { Project, ShapeLayer } from "../../../../packages/schema/ts/project";
import { fontFaceCss } from "./fonts";
import { drawableMatte, matteMask, maskStyle } from "./mattes";
import { findUnsupported } from "./support";
import { textCss, textLook } from "./textAnim";

const word = {
  id: "w", type: "text" as const, startMs: 0, endMs: 1000, text: "A&B",
  style: { fontFamily: "Helvetica", sizeRel: 0.3, color: "#FFFFFF", weight: 900 },
};
const clip = {
  id: "c", type: "video_region" as const, startMs: 0, endMs: 1000,
  geometry: { keyframes: [{ tMs: 0, x: 0, y: 0, w: 1, h: 1 }] },
  slot: { slotId: "s", signature: { refFrames: [], minContinuousMs: 1000 }, source: null },
  matte: { layerId: "w" },
};

describe("mattes (ADR 0003)", () => {
  it("draw a text matte as an inline SVG image, escaped, opaque only on the text", () => {
    const m = decodeURIComponent(matteMask(word, false, 100, 50, 0, 30)!);
    expect(m.startsWith('url("data:image/svg+xml;utf8,')).toBe(true);
    expect(m).toContain(">A&amp;B</div></foreignObject>");
    expect(m).toContain(";color:white;");
    expect(m).toContain(";-webkit-font-smoothing:antialiased"); // as thin as the drawn text
    expect(m).not.toContain("<filter");
    // inverse: the same drawing with its alpha inverted (not an SVG <mask>: Chrome paints no
    // foreignObject inside one, the matte would be the whole frame)
    const inv = decodeURIComponent(matteMask(word, true, 100, 50, 0, 30)!);
    expect(inv).toContain('<feFuncA type="table" tableValues="1 0"/>');
    expect(inv).toContain('<g filter="url(#inv)"><foreignObject');
    expect(inv).not.toContain("<mask");
  });

  it("set a text matte with the drawn text's own CSS, so both are laid out alike", () => {
    const t = { ...word, position: { x: 0.3, y: 0.7 }, style: { ...word.style, letterSpacing: 0.1, italic: true } };
    const look = textLook(t, 0, 30, 30, 50);
    const css = textCss(t, look, 100, 50);
    expect(css).toMatchObject({ left: "30px", top: "35px", fontSize: "15px", letterSpacing: "0.1em", paddingLeft: "0.1em" });
    const m = decodeURIComponent(matteMask(t, false, 100, 50, 0, 30)!);
    const style = /<div xmlns="http:\/\/www.w3.org\/1999\/xhtml" style="([^"]*)">/.exec(m)![1]!.replace(/&quot;/g, '"');
    const kebab = (k: string) => k.replace(/[A-Z]/g, (c) => `-${c.toLowerCase()}`);
    expect(style).toBe(Object.entries({ ...css, color: "white" }).map(([k, v]) => `${kebab(k)}:${v}`).join(";"));
    expect(style).toContain('font-family:"Helvetica", "Noto Sans", sans-serif;font-weight:900;font-style:italic');
  });

  it("embed the bundled faces of the text's family, so the matte is set in the drawn text's font", () => {
    const arial = { ...word, style: { ...word.style, fontFamily: "Arial" } };
    const m = decodeURIComponent(matteMask(arial, false, 100, 50, 0, 30)!);
    expect(m).toContain(`<style>${fontFaceCss("Arial")}</style><foreignObject `);
    expect(m).toContain('@font-face{font-family:"Arial";src:url("data:font/ttf;base64,');
    expect(m.match(/@font-face/g)).toHaveLength(1); // only the faces this text needs
    // a family that is not bundled embeds nothing
    expect(decodeURIComponent(matteMask(word, false, 100, 50, 0, 30)!)).not.toContain("<style>");
  });

  it("stretch a text matte by scaleY about the text's centre, as the drawn text is", () => {
    const tall = { ...word, style: { ...word.style, scaleY: 1.8 } };
    const m = decodeURIComponent(matteMask(tall, false, 100, 50, 0, 30)!);
    expect(m).toContain(";transform:translate(-50%, -50%) scale(1, 1.8);");
  });

  it("draw an outlined text as its outline only, in the text's colour", () => {
    const lined = { ...word, style: { ...word.style, outlineRel: 0.04 } };
    const m = decodeURIComponent(matteMask(lined, false, 100, 50, 0, 30)!);
    expect(m).toContain(`;-webkit-text-fill-color:transparent;-webkit-text-stroke:2px ${word.style.color}`);
    expect(decodeURIComponent(matteMask(word, false, 100, 50, 0, 30)!)).not.toContain("text-stroke");
  });

  it("line the frame-sized mask up with the element's box", () => {
    expect(maskStyle("url(x)", { left: 30, top: 10 }, 100, 50)).toMatchObject({ maskPosition: "-30px -10px", maskSize: "100px 50px" });
  });

  it("refuse a video matte, or a source with blocks a matte cannot draw", () => {
    expect(drawableMatte(word)).toBe(true);
    expect(drawableMatte({ ...word, animation: { in: "fade" } })).toBe(true);
    expect(drawableMatte({ ...word, tracks: { opacity: [{ tMs: 0, v: 0 }], scale: [{ tMs: 0, v: 2 }] } })).toBe(true);
    expect(drawableMatte({ ...word, tracks: { blur: [{ tMs: 0, v: 4 }] } })).toBe(false);
    expect(drawableMatte({ ...word, clip: { shape: "rect" } })).toBe(false);
    expect(drawableMatte({ ...word, blend: "screen" })).toBe(false);
    const project = (layers: unknown[]) => ({ layers }) as unknown as Project;
    expect(findUnsupported(project([clip, word]))).toEqual([]);
    expect(findUnsupported(project([clip, { ...word, animation: { in: "scale_in" } }]))).toEqual([]);
    expect(findUnsupported(project([clip, { ...clip, id: "w", matte: undefined }]))).toEqual([{ layerId: "c", feature: "block:matte" }]);
  });

  const svgAt = (src: Parameters<typeof matteMask>[0], frame: number, inverse = false) =>
    decodeURIComponent(matteMask(src, inverse, 100, 50, frame, 30)!);

  it("draw a static source the same at every frame", () => {
    expect(svgAt(word, 0)).toBe(svgAt(word, 20));
    expect(svgAt(word, 0)).not.toContain("<g");
  });

  it("follow a text source's in animation at the source's own time", () => {
    const fading = { ...word, startMs: 500, animation: { in: "fade" as const, durationMs: 400 } }; // 12 frames
    expect(svgAt(fading, 15)).toContain(";opacity:0;"); // the source's first frame
    expect(svgAt(fading, 21)).toContain(";opacity:0.5;");
    expect(svgAt(fading, 27)).toContain(";opacity:1;"); // done: fully opaque
    const rising = { ...word, animation: { in: "scale_in" as const, durationMs: 400 } };
    expect(svgAt(rising, 0)).toContain("scale(0.85, 0.85)");
    expect(svgAt({ ...word, animation: { in: "typewriter" as const, durationMs: 400 } }, 0)).toContain("></div>");
  });

  it("apply transform and opacity tracks about the anchor, like blockLook", () => {
    const zoom = { ...word, tracks: { scale: [{ tMs: 0, v: 1 }, { tMs: 1000, v: 2 }], opacity: [{ tMs: 0, v: 0.5 }] } };
    const m = svgAt(zoom, 15); // 500 ms (+1 ms slack): scale ~1.5 about the frame centre (50, 25)
    expect(m).toMatch(/translate\(50\.00 25\.00\) rotate\(0\.000\) scale\(1\.50\d+\) translate\(-50\.00 -25\.00\)/);
    expect(m).toContain('opacity="0.5000"');
    expect(svgAt(zoom, 15, true)).toContain('opacity="0.5000"'); // a half-strength hole when inverse
  });

  it("move a shape source with its geometry keyframes", () => {
    const bar: ShapeLayer = {
      id: "b", type: "shape", startMs: 0, endMs: 1000, fill: { kind: "solid", color: "#FFFFFF" },
      geometry: { keyframes: [{ tMs: 0, x: 0, y: 0, w: 0.5, h: 1 }, { tMs: 1000, x: 0.5, y: 0, w: 0.5, h: 1 }] },
    };
    expect(svgAt(bar, 0)).toContain('<rect x="0.0" y="0.0" width="50.0" height="50.0"');
    expect(svgAt(bar, 15)).toContain('<rect x="25.0"');
  });
});
