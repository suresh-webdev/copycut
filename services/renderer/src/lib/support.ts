import type { Project } from "../../../../packages/schema/ts/project";

// What this renderer reproduces at full quality. Anything else must be declared in
// project.warnings, otherwise rendering is refused (CLAUDE.md §2.5: never silently approximate).
export const SUPPORTED_TRANSITIONS = new Set(["cut", "fade", "dip_to_black"]);
export const SUPPORTED_EFFECTS = new Set<string>(["silhouette_white"]);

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
      if (!SUPPORTED_EFFECTS.has(e.type)) out.push({ layerId: layer.id, feature: `effect:${e.type}` });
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
