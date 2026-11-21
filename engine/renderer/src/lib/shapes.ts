// Clip shapes and the deterministic hash used by lib/blocks.ts (ADR 0003). Pure.

/** Star polygon (5 points) or circle covering `r` of the box diagonal, from (cx, cy), as a clip-path. */
export function shapeClip(shape: "star" | "circle", r: number, w: number, h: number, cx = w / 2, cy = h / 2): string {
  const outer = r * Math.hypot(w, h); // r = 1 covers the box from the centre with any shape
  if (shape === "circle") return `circle(${(outer / 2).toFixed(1)}px at ${cx}px ${cy}px)`;
  const pts: string[] = [];
  for (let i = 0; i < 10; i++) {
    const rad = i % 2 === 0 ? outer : outer * 0.45; // the star's inner points
    const a = -Math.PI / 2 + (i * Math.PI) / 5;
    pts.push(`${(cx + rad * Math.cos(a)).toFixed(1)}px ${(cy + rad * Math.sin(a)).toFixed(1)}px`);
  }
  return `polygon(${pts.join(", ")})`;
}

/** The tiles shown at progress p (0..1) of a tile reveal, as a clip-path of rectangles: the
 * first tile at 0, every tile at 1. */
export function tilesClip(cols: number, rows: number, order: number[], p: number, w: number, h: number): string {
  const shown = Math.min(order.length, Math.floor(p * order.length) + 1);
  const tw = w / cols;
  const th = h / rows;
  const rects = order.slice(0, shown).map((k) => {
    const col = k % cols;
    const row = Math.floor(k / cols);
    const x = (col * tw).toFixed(3);
    const y = (row * th).toFixed(3);
    const right = ((col + 1) * tw).toFixed(3);
    const bottom = ((row + 1) * th).toFixed(3);
    // Adjacent cells must round the same shared boundary.
    return `M${x} ${y}H${right}V${bottom}H${x}z`;
  });
  return `path('${rects.join(" ")}')`;
}

/** Deterministic 0..1 from integers (no randomness in the renderer). */
export function hash01(...n: number[]): number {
  let x = 2166136261;
  for (const v of n) x = Math.imul(x ^ (v | 0), 16777619);
  return ((x >>> 0) % 10007) / 10007;
}
