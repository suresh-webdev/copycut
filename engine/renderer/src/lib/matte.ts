import type { Project, VideoRegionLayer } from "../../../../packages/schema/ts/project";
import { boxAt } from "./geometry";
import { trackValue } from "./blocks";
import { msToFrame } from "./time";

/**
 * Footage an editor (Resolve, Premiere) can show as a plain clip with ONE static transform: a
 * filled slot that is not a cut-out, has no effects other than `color_correct`/`color_grade`,
 * and whose box never moves or resizes (opacity may animate: the matte carries it). A corrected
 * or graded clip goes to the editor as the untouched original, the look listed in the package's text sheet, so the colourist starts from
 * the original. MUST match `exports_as_clip` in engine/exporter/timeline.py. Everything else
 * is baked into the export overlay.
 */
export function exportsAsClip(layer: VideoRegionLayer): boolean {
  const [first, ...rest] = layer.geometry.keyframes;
  const still = rest.every((k) => k.x === first.x && k.y === first.y && k.w === first.w && k.h === first.h);
  const plain = (layer.effects ?? []).every((e) => e.type === "color_grade" || e.type === "color_correct");
  // ADR 0003 blocks animate or reshape the picture: the overlay carries them. An opacity track
  // alone (a fade or dip) is a hole whose opacity follows it, so the clip still exports.
  const tracksOtherThanOpacity = Object.keys(layer.tracks ?? {}).some((k) => k !== "opacity");
  const blocks = tracksOtherThanOpacity || [layer.clip, layer.slices, layer.matte, layer.blend].some((b) => b !== undefined);
  return layer.slot.source != null && !layer.cutout && plain && still && !blocks
    && !layer.geometry.sourceTurn && !layer.timeMap;
}

export interface Hole {
  x: number;
  y: number;
  w: number;
  h: number;
  opacity: number;
}

/**
 * Where the export overlay must be see-through at `frame`: the visible part (box ∩ mask) of
 * every clip-exported region, with its opacity, in output-relative units. Pure.
 */
export function holesAt(project: Project, frame: number): Hole[] {
  const fps = project.meta.fps;
  const holes: Hole[] = [];
  for (const layer of project.layers) {
    if (layer.type !== "video_region" || !exportsAsClip(layer)) continue;
    const from = msToFrame(layer.startMs, fps);
    const total = Math.max(1, msToFrame(layer.endMs, fps) - from);
    const rel = frame - from;
    if (rel < 0 || rel >= total) continue;
    const tMs = (rel / fps) * 1000;
    const box = boxAt(layer.geometry.keyframes, tMs);
    let { x, y, w, h } = box;
    if (layer.mask) {
      const m = boxAt(layer.mask.keyframes, tMs);
      const x2 = Math.min(x + w, m.x + m.w);
      const y2 = Math.min(y + h, m.y + m.h);
      x = Math.max(x, m.x);
      y = Math.max(y, m.y);
      w = x2 - x;
      h = y2 - y;
    }
    const opacity = box.opacity * trackValue(layer.tracks?.opacity, tMs, 1); // a fade is an opacity track
    if (w > 0 && h > 0 && opacity > 0) holes.push({ x, y, w, h, opacity });
  }
  return holes;
}
