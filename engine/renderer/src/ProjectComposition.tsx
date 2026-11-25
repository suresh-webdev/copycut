import type React from "react";
import { useMemo } from "react";
import { AbsoluteFill, Audio, Sequence, useCurrentFrame, useVideoConfig } from "remotion";
import type { Asset, Layer, Project } from "../../../packages/schema/ts/project";
import { ShapeLayer } from "./layers/ShapeLayer";
import { TextLayer } from "./layers/TextLayer";
import { VideoRegion } from "./layers/VideoRegion";
import { exportsAsClip, holesAt } from "./lib/matte";
import { matteMask } from "./lib/mattes";
import { loadBundledFonts } from "./lib/fonts";

loadBundledFonts();
import { mediaSrc } from "./lib/media";
import { msToFrame } from "./lib/time";

export interface ProjectProps {
  project: Project;
  /**
   * Editor-export overlay (engine/exporter): transparent frame with the background drawn as a
   * matte that has holes where clip-exported footage shows. Text, cut-outs and footage with
   * effects are drawn as usual; clip-exported footage and the soundtrack are left out.
   */
  overlay?: boolean;
  [key: string]: unknown;
}

const Matte: React.FC<{ project: Project }> = ({ project }) => {
  const frame = useCurrentFrame();
  const { width, height } = useVideoConfig();
  const holes = holesAt(project, frame);
  return (
    <svg width={width} height={height} style={{ position: "absolute", inset: 0 }}>
      <defs>
        <mask id="holes" maskUnits="userSpaceOnUse" x={0} y={0} width={width} height={height}>
          <rect width={width} height={height} fill="#ffffff" />
          {holes.map((h, i) => (
            <rect key={i} x={h.x * width} y={h.y * height} width={h.w * width} height={h.h * height} fill="#000000" fillOpacity={h.opacity} />
          ))}
        </mask>
      </defs>
      <rect width={width} height={height} fill={project.background.color ?? "#000000"} mask="url(#holes)" />
    </svg>
  );
};

/** Pure function of the project JSON (CLAUDE.md §9). No network, no randomness, no clock. */
export const ProjectComposition: React.FC<ProjectProps> = ({ project, overlay = false }) => {
  const { fps, width, height } = useVideoConfig();
  const frame = useCurrentFrame(); // animating matte sources are drawn at this frame
  const assets = useMemo(() => new Map<string, Asset>((project.assets ?? []).map((a) => [a.id, a])), [project.assets]);
  const layers = useMemo(
    () => project.layers.map((l, i) => ({ l, i })).sort((a, b) => (a.l.zIndex ?? 0) - (b.l.zIndex ?? 0) || a.i - b.i),
    [project.layers],
  );

  // ADR 0003 mattes: each layer's mask from its source layer; a source is not drawn itself
  const byId = useMemo(() => new Map(project.layers.map((l) => [l.id, l])), [project.layers]);
  const matteSources = useMemo(() => new Set(project.layers.flatMap((l) => (l.matte ? [l.matte.layerId] : []))), [project.layers]);
  const maskOf = (l: Layer): string | undefined => {
    const src = l.matte ? byId.get(l.matte.layerId) : undefined;
    return src ? (matteMask(src, l.matte?.mode === "inverse", width, height, frame, fps) ?? undefined) : undefined;
  };

  const musicId = project.music?.assetId;
  const music = musicId ? assets.get(musicId) : undefined;

  return (
    <AbsoluteFill style={{ backgroundColor: overlay ? "transparent" : (project.background.color ?? "#000000") }}>
      {music?.uri && !overlay ? (
        // offsetMs: the point in the song that plays at frame 0 (e.g. one section of a template)
        <Audio src={mediaSrc(music.uri)} trimBefore={msToFrame(project.music?.offsetMs ?? 0, fps)} />
      ) : null}
      {overlay ? <Matte project={project} /> : null}
      {layers.map(({ l }) => {
        if (overlay && l.type === "video_region" && exportsAsClip(l)) return null;
        if (matteSources.has(l.id)) return null; // drawn as another layer's matte
        const from = msToFrame(l.startMs, fps);
        const dur = Math.max(1, msToFrame(l.endMs, fps) - from);
        return (
          <Sequence key={l.id} from={from} durationInFrames={dur} layout="none" name={l.id}>
            {l.type === "video_region" ? (
              <VideoRegion layer={l} assets={assets} mask={maskOf(l)} />
            ) : l.type === "text" ? (
              <TextLayer layer={l} mask={maskOf(l)} />
            ) : (
              <ShapeLayer layer={l} mask={maskOf(l)} />
            )}
          </Sequence>
        );
      })}
    </AbsoluteFill>
  );
};
