import { cancelRender, continueRender, delayRender } from "remotion";
import leagueGothic from "../fonts/LeagueGothic-wdth.ttf";

// Fonts bundled with the renderer (SIL Open Font License, licences next to the files), so a
// template can name a face the render machine does not have. Loaded from the bundle itself: no
// network. Approved 2026-11-25 for titles in extra-condensed faces (v19, v25): every installed
// font drew them half again as wide and they spilled across the frame.
// League Gothic is a width-variable font; the schema has no width field, so its narrow widths
// are registered as families of their own (a face pinned to one width is drawn at it).
export const BUNDLED_FONTS: { family: string; src: string; descriptors: FontFaceDescriptors }[] = [
  { family: "League Gothic", src: leagueGothic, descriptors: { stretch: "75% 100%" } },
  { family: "League Gothic Semi Condensed", src: leagueGothic, descriptors: { stretch: "87.5%" } },
  { family: "League Gothic Condensed", src: leagueGothic, descriptors: { stretch: "75%" } },
];

let loading = false;

/** Register the bundled fonts once, holding the render until they are ready. */
export function loadBundledFonts(): void {
  if (loading || typeof document === "undefined") return;
  loading = true;
  const handle = delayRender("bundled fonts");
  Promise.all(
    BUNDLED_FONTS.map(({ family, src, descriptors }) => {
      const face = new FontFace(family, `url(${src})`, descriptors);
      document.fonts.add(face);
      return face.load();
    }),
  ).then(
    () => continueRender(handle),
    (err: unknown) => cancelRender(err),
  );
}
