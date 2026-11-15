import type React from "react";
import { useMemo } from "react";
import { AbsoluteFill, Audio, Sequence, useVideoConfig } from "remotion";
import type { Asset, Project } from "../../../packages/schema/ts/project";
import { TextLayer } from "./layers/TextLayer";
import { VideoRegion } from "./layers/VideoRegion";
import { mediaSrc } from "./lib/media";
import { msToFrame } from "./lib/time";

export interface ProjectProps {
  project: Project;
  [key: string]: unknown;
}

/** Pure function of the project JSON (CLAUDE.md §9). No network, no randomness, no clock. */
export const ProjectComposition: React.FC<ProjectProps> = ({ project }) => {
  const { fps } = useVideoConfig();
  const assets = useMemo(() => new Map<string, Asset>((project.assets ?? []).map((a) => [a.id, a])), [project.assets]);
  const layers = useMemo(
    () => project.layers.map((l, i) => ({ l, i })).sort((a, b) => (a.l.zIndex ?? 0) - (b.l.zIndex ?? 0) || a.i - b.i),
    [project.layers],
  );

  const musicId = project.music?.assetId;
  const music = musicId ? assets.get(musicId) : undefined;

  return (
    <AbsoluteFill style={{ backgroundColor: project.background.color ?? "#000000" }}>
      {music?.uri ? <Audio src={mediaSrc(music.uri)} /> : null}
      {layers.map(({ l }) => {
        const from = msToFrame(l.startMs, fps);
        const dur = Math.max(1, msToFrame(l.endMs, fps) - from);
        return (
          <Sequence key={l.id} from={from} durationInFrames={dur} layout="none" name={l.id}>
            {l.type === "video_region" ? <VideoRegion layer={l} assets={assets} /> : <TextLayer layer={l} />}
          </Sequence>
        );
      })}
    </AbsoluteFill>
  );
};
