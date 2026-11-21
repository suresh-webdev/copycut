import type React from "react";

const TAP_COUNT = 13;

export const smearFilterId = (id: string): string => `smear-${id}`;

/** Average the footage along the direction of the simulated camera movement. */
export const MotionSmear: React.FC<{ id: string; dx: number; dy: number }> = ({ id, dx, dy }) => (
  <svg width={0} height={0} style={{ position: "absolute" }} aria-hidden>
    <filter id={smearFilterId(id)} x="-50%" y="-50%" width="200%" height="200%"
      colorInterpolationFilters="sRGB">
      {Array.from({ length: TAP_COUNT }, (_, index) => {
        const position = index / (TAP_COUNT - 1) - 0.5;
        return <feOffset key={index} in="SourceGraphic" dx={dx * position}
          dy={dy * position} result={`tap${index}`} />;
      })}
      {Array.from({ length: TAP_COUNT - 1 }, (_, index) => {
        const n = index + 1;
        return <feComposite key={n} in={n === 1 ? "tap0" : `mix${n - 1}`}
          in2={`tap${n}`} operator="arithmetic" k2={n / (n + 1)} k3={1 / (n + 1)}
          result={`mix${n}`} />;
      })}
    </filter>
  </svg>
);
