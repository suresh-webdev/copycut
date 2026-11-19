// "scramble" text-in animation: every character starts as a random glyph and locks to its
// final value one by one. Deterministic (hash of position + step) because compositions must be
// pure functions of the project JSON — no Math.random.
const GLYPHS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789";
const STEP_MS = 83; // glyphs change every ~2.5 frames at 30 fps, as measured on the Himachal Reel
const LOCK_FROM = 0.45; // nothing locks before this fraction of the animation

function hash(a: number, b: number): number {
  let h = (a * 374761393 + b * 668265263) | 0;
  h = Math.imul(h ^ (h >>> 13), 1274126177);
  return (h ^ (h >>> 16)) >>> 0;
}

/** Text shown `tMs` after the layer starts, for a scramble lasting `durationMs`. */
export function scrambleText(text: string, tMs: number, durationMs: number): string {
  if (durationMs <= 0 || tMs >= durationMs) return text;
  const progress = Math.max(0, tMs) / durationMs;
  const step = Math.floor(Math.max(0, tMs) / STEP_MS);
  const chars = [...text];
  const n = chars.length;
  return chars
    .map((ch, i) => {
      if (ch.trim() === "") return ch; // keep whitespace so the layout does not jump
      // lock order is a fixed shuffle of positions, spread over the last part of the animation
      const order = hash(i, n) % n;
      const lockAt = LOCK_FROM + (1 - LOCK_FROM) * (order / n);
      if (progress >= lockAt) return ch;
      return GLYPHS[hash(i + 1, step + 1) % GLYPHS.length]!;
    })
    .join("");
}
