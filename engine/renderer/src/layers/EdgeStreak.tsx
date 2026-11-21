import type React from "react";

export const edgeStreakFilterId = (id: string): string => `edge-streak-${id}`;

/** Feather a horizontal streak from the current picture over its two outside edges. */
export const EdgeStreak: React.FC<{ id: string; amount: number; width: number }> = ({
  id, amount, width,
}) => (
  <svg width={0} height={0} style={{ position: "absolute" }} aria-hidden>
    <filter id={edgeStreakFilterId(id)} x="-25%" y="0%" width="150%" height="100%"
      colorInterpolationFilters="sRGB">
      <feGaussianBlur in="SourceGraphic" stdDeviation={`${amount} 0`} edgeMode="duplicate"
        result="streak" />
      <feFlood x="-25%" y="0%" width="43%" height="100%" floodColor="white" result="left" />
      <feFlood x="82%" y="0%" width="43%" height="100%" floodColor="white" result="right" />
      <feMerge result="edges">
        <feMergeNode in="left" />
        <feMergeNode in="right" />
      </feMerge>
      <feGaussianBlur in="edges" stdDeviation={`${width * 0.055} 0`} result="feather" />
      <feComposite in="streak" in2="feather" operator="in" result="streakedEdges" />
      <feComposite in="streakedEdges" in2="SourceGraphic" operator="over" />
    </filter>
  </svg>
);
