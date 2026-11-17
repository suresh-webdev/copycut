import type { Effect, Project } from "../../../../packages/schema/ts/project";

// What this renderer reproduces at full quality. Anything else must be declared in
// project.warnings, otherwise rendering is refused (CLAUDE.md §2.5: never silently approximate).
export const SUPPORTED_TRANSITIONS = new Set(["cut", "fade", "dip_to_black"]);
export const SUPPORTED_EFFECTS = new Set<string>(["silhouette_white", "color_grade"]);

// color_grade {look: "cinematic", strength 0..1} (set by the editor's set_color_strength).
// At full strength: a little more contrast, a little less saturation, a touch of warmth and a
// hair darker. Kept subtle on purpose so skin tones stay natural (CLAUDE.md §6).
const CINEMATIC = { contrast: 0.12, saturate: -0.1, sepia: 0.08, brightness: -0.02 };

/** CSS filter for a color_grade effect, or null when its params are not a look we reproduce. */
export function colorGradeFilter(effect: Effect): string | null {
  const look = effect.params?.["look"];
  const strength = effect.params?.["strength"];
  if (look !== "cinematic" || typeof strength !== "number" || !(strength >= 0 && strength <= 1)) {
    return null;
  }
  const f = (base: number, delta: number): string => (base + delta * strength).toFixed(4);
  return (
    `contrast(${f(1, CINEMATIC.contrast)}) saturate(${f(1, CINEMATIC.saturate)}) ` +
    `sepia(${f(0, CINEMATIC.sepia)}) brightness(${f(1, CINEMATIC.brightness)})`
  );
}

/**
 * The layer's effects as one CSS filter, applied in their listed order (the editor puts
 * color_grade first, so a silhouette flash after it stays pure white). Unsupported effects add
 * nothing here: they are refused by `undeclaredUnsupported` before rendering.
 */
export function effectsFilter(effects: Effect[]): string | undefined {
  const parts = effects.map((e) =>
    e.type === "silhouette_white" ? "brightness(0) invert(1)" : e.type === "color_grade" ? colorGradeFilter(e) : null,
  );
  return parts.filter((p): p is string => p !== null).join(" ") || undefined;
}

function isSupportedEffect(effect: Effect): boolean {
  if (effect.type === "color_grade") return colorGradeFilter(effect) !== null;
  return SUPPORTED_EFFECTS.has(effect.type);
}

export interface Unsupported {
  layerId: string;
  feature: string;
}

export function findUnsupported(project: Project): Unsupported[] {
  const out: Unsupported[] = [];
  for (const layer of project.layers) {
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
