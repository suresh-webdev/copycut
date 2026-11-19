import type React from "react";
import { Composition } from "remotion";
import type { Project } from "../../../packages/schema/ts/project";
import himachal from "../../../templates/himachal_v1.json";
import { ProjectComposition, type ProjectProps } from "./ProjectComposition";
import { undeclaredUnsupported } from "./lib/support";
import { msToFrame } from "./lib/time";

// Projects arrive as input props (`--props=project.json` → { "project": {...} }) and have
// already passed server-side validation (packages/schema). Default = Himachal template preview.
export const Root: React.FC = () => (
  <Composition
    id="Project"
    component={ProjectComposition}
    defaultProps={{ project: himachal as unknown as Project } satisfies ProjectProps}
    calculateMetadata={({ props }) => {
      const p = props.project;
      const bad = undeclaredUnsupported(p);
      if (bad.length > 0) {
        throw new Error(`Unsupported features not declared in warnings: ${bad.map((b) => `${b.layerId}:${b.feature}`).join(", ")}`);
      }
      return {
        durationInFrames: msToFrame(p.meta.durationMs, p.meta.fps),
        fps: p.meta.fps,
        width: p.meta.width,
        height: p.meta.height,
      };
    }}
  />
);
