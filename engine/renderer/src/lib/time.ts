// ms → frame with the SAME rounding rule as engine/exporter/timecode.py (round half up),
// so renders and exported timelines cut on identical frames.
const EXACT: Array<[number, number, number]> = [
  [29.97, 30000, 1001],
  [59.94, 60000, 1001],
  [23.976, 24000, 1001],
];

export function exactRate(fps: number): { num: number; den: number } {
  for (const [approx, num, den] of EXACT) {
    if (Math.abs(fps - approx) < 0.01) return { num, den };
  }
  return { num: fps, den: 1 };
}

export function msToFrame(ms: number, fps: number): number {
  if (ms < 0) throw new RangeError("ms must be >= 0");
  const { num, den } = exactRate(fps);
  // integer arithmetic: frames = ms * num / (1000 * den), round half up
  return Math.floor((2 * ms * num + 1000 * den) / (2 * 1000 * den));
}

// A local key can subtract two independently rounded timeline times.
export const FRAME_MS_SLACK = 1;
