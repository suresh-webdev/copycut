import type { Effect, Project } from "../../../../packages/schema/ts/project";

// What this renderer reproduces at full quality. Anything else must be declared in
// project.warnings, otherwise rendering is refused (CLAUDE.md §2.5: never silently approximate).
export const SUPPORTED_TRANSITIONS = new Set([
  "cut", "fade", "dip_to_black", "zoom_blur", "glitch", "flash", "shape_wipe", "grid_reveal",
]);
export const SUPPORTED_EFFECTS = new Set<string>([
  "silhouette_white", "color_grade", "color_correct", "invert", "grid_lines",
]);

// color_grade {look: "cinematic", strength 0..1} (set by the editor's set_color_strength).
// At full strength: a little more contrast, a little less saturation, a touch of warmth and a
// hair darker. Kept subtle on purpose so skin tones stay natural (CLAUDE.md §6).
const CINEMATIC = { contrast: 0.12, saturate: -0.1, sepia: 0.08, brightness: -0.02 };

// Stylised looks measured on reference Reels (v3's sepia photo; black and white).
const STYLE_LOOKS: Record<string, (s: number) => string> = {
  sepia: (s) => `sepia(${s.toFixed(4)})`,
  bw: (s) => `grayscale(${s.toFixed(4)})`,
};

/** CSS filter for a color_grade effect, or null when its params are not a look we reproduce. */
export function colorGradeFilter(effect: Effect): string | null {
  const look = effect.params?.["look"];
  const strength = effect.params?.["strength"];
  if (typeof strength !== "number" || !(strength >= 0 && strength <= 1)) return null;
  const styled = typeof look === "string" ? STYLE_LOOKS[look] : undefined;
  if (styled && Object.keys(effect.params ?? {}).length === 2) return styled(strength);
  if (look !== "cinematic") return null;
  const f = (base: number, delta: number): string => (base + delta * strength).toFixed(4);
  return (
    `contrast(${f(1, CINEMATIC.contrast)}) saturate(${f(1, CINEMATIC.saturate)}) ` +
    `sepia(${f(0, CINEMATIC.sepia)}) brightness(${f(1, CINEMATIC.brightness)})`
  );
}

/** color_correct params (set by the footage grader). MUST match `_CORRECT_BOUNDS` in
 * packages/schema/python/src/copycut_schema/validate.py. */
export interface ColorCorrect {
  gains: [number, number, number];
  scale: number;
  offset: number;
  gamma: number;
}

const CORRECT_BOUNDS = { gain: [0.5, 2], scale: [0.5, 2], offset: [-0.5, 0.5], gamma: [0.5, 2] } as const;

function inBounds(v: unknown, [lo, hi]: readonly [number, number]): v is number {
  return typeof v === "number" && v >= lo && v <= hi;
}

/** The params of a color_correct effect, or null when they are not a correction we reproduce. */
export function colorCorrectParams(effect: Effect): ColorCorrect | null {
  const p = effect.params ?? {};
  const gains = p["gains"];
  if (effect.type !== "color_correct" || Object.keys(p).length !== 4) return null;
  if (!Array.isArray(gains) || gains.length !== 3 || !gains.every((g) => inBounds(g, CORRECT_BOUNDS.gain))) return null;
  const { scale, offset, gamma } = p;
  if (!inBounds(scale, CORRECT_BOUNDS.scale) || !inBounds(offset, CORRECT_BOUNDS.offset) || !inBounds(gamma, CORRECT_BOUNDS.gamma)) {
    return null;
  }
  return { gains: gains as [number, number, number], scale, offset, gamma };
}

/** Id of the inline SVG filter that carries a layer's color_correct (layer ids are unique). */
export function correctFilterId(layerId: string): string {
  return `cc-${layerId.replace(/[^A-Za-z0-9_-]/g, "_")}`;
}

/** color_grade auto look (footage grader, services/footage/look.py). MUST match AUTO_LOOKS and
 * `_auto_look_ok` in packages/schema/python/src/copycut_schema/validate.py. */
export interface AutoLook {
  strength: number;
  curves: { r: number[]; g: number[]; b: number[] };
  saturation: number;
  skinProtect: number;
}

const AUTO_LOOKS = new Set(["golden_warm", "lush_vivid", "muted_film", "clean_airy", "night"]);

function isTable(t: unknown): t is number[] {
  return Array.isArray(t) && t.length >= 2 && t.length <= 64 && t.every((v) => inBounds(v, [0, 1]));
}

/** The numbers of an auto look, or null when the effect is not a well-formed auto look. */
export function autoLookParams(effect: Effect): AutoLook | null {
  const p = effect.params ?? {};
  if (effect.type !== "color_grade" || !AUTO_LOOKS.has(p["look"] as string) || Object.keys(p).length !== 5) return null;
  const { strength, saturation, skinProtect } = p;
  const curves = p["curves"] as Record<string, unknown> | undefined;
  if (!inBounds(strength, [0, 1]) || !inBounds(saturation, [0.5, 1.5]) || !inBounds(skinProtect, [0, 1])) return null;
  if (!curves || Object.keys(curves).length !== 3 || !isTable(curves["r"]) || !isTable(curves["g"]) || !isTable(curves["b"])) {
    return null;
  }
  return { strength, saturation, skinProtect, curves: { r: curves["r"], g: curves["g"], b: curves["b"] } };
}

export function lookFilterId(layerId: string): string {
  return `lk-${layerId.replace(/[^A-Za-z0-9_-]/g, "_")}`;
}

/** A tone table at `strength`: blended with the straight line (0 = no change). */
export function tableAt(t: number[], strength: number): number[] {
  return t.map((y, i) => (1 - strength) * (i / (t.length - 1)) + strength * y);
}

// Skin-tone mask, as alpha rows of feColorMatrix: a product of three soft ramps on sRGB values.
// MUST match SKIN_* in services/footage/src/copycut_footage/look.py.
export const SKIN_RAMPS = [
  [20, -20, 0, -0.2], // red above green: not foliage, sky or grey
  [0, 15, -15, 0], // green above blue: not pink, magenta or blue
  [-4, 0, 4, 2.4], // not strongly saturated orange (sunsets, paint)
] as const;

/**
 * The layer's effects as one CSS filter, applied in their listed order (color_correct first,
 * then color_grade, so a silhouette flash after them stays pure white). color_correct points at
 * the layer's inline SVG filter (`CorrectFilter` in VideoRegion). Unsupported effects add
 * nothing here: they are refused by `undeclaredUnsupported` before rendering.
 */
export function effectsFilter(effects: Effect[], layerId: string, tMs = 0): string | undefined {
  const parts = effects.map((e) => {
    if (e.type === "silhouette_white") return "brightness(0) invert(1)";
    if (e.type === "invert") {
      const from = (e.params?.["fromMs"] as number | undefined) ?? 0;
      const to = (e.params?.["toMs"] as number | undefined) ?? Number.POSITIVE_INFINITY;
      return tMs >= from && tMs < to ? "invert(1)" : null;
    }
    if (e.type === "color_grade") return autoLookParams(e) ? `url(#${lookFilterId(layerId)})` : colorGradeFilter(e);
    if (e.type === "color_correct" && colorCorrectParams(e)) return `url(#${correctFilterId(layerId)})`;
    return null;
  });
  return parts.filter((p): p is string => p !== null).join(" ") || undefined;
}

function isSupportedEffect(effect: Effect): boolean {
  if (effect.type === "color_grade") return colorGradeFilter(effect) !== null || autoLookParams(effect) !== null;
  if (effect.type === "color_correct") return colorCorrectParams(effect) !== null;
  return SUPPORTED_EFFECTS.has(effect.type);
}

export interface Unsupported {
  layerId: string;
  feature: string;
}

// ADR 0003 blocks are drawn by lib/blocks.ts, except mattes (one layer shown through another
// needs cross-layer masking) and path clips; those must be declared like any other gap.

export function findUnsupported(project: Project): Unsupported[] {
  const out: Unsupported[] = [];
  for (const layer of project.layers) {
    if (layer.matte) out.push({ layerId: layer.id, feature: "block:matte" });
    if (layer.clip?.shape === "path") out.push({ layerId: layer.id, feature: "clip:path" });
    if (layer.type !== "video_region") continue;
    for (const t of [layer.transitionIn, layer.transitionOut]) {
      if (t && !SUPPORTED_TRANSITIONS.has(t.type)) {
        out.push({ layerId: layer.id, feature: `transition:${t.type}` });
      }
    }
    for (const e of layer.effects ?? []) {
      if (!isSupportedEffect(e)) out.push({ layerId: layer.id, feature: `effect:${e.type}` });
    }
  }
  return out;
}

/** Unsupported features not acknowledged by an UNSUPPORTED_EFFECT warning on the same layer. */
export function undeclaredUnsupported(project: Project): Unsupported[] {
  const declared = new Set(
    (project.warnings ?? [])
      .filter((w) => w.code === "UNSUPPORTED_EFFECT" && w.layerId)
      .map((w) => w.layerId),
  );
  return findUnsupported(project).filter((u) => !declared.has(u.layerId));
}
