import { cancelRender, continueRender, delayRender } from "remotion";
import leagueGothic from "../fonts/LeagueGothic-wdth.ttf?inline";
import notoSerifCondensed from "../fonts/NotoSerifDisplay-CondensedSemiBold.ttf?inline";
import arimo from "../fonts/Arimo-wght.ttf?inline";
import cousine from "../fonts/Cousine-Regular.ttf?inline";
import gelasio from "../fonts/Gelasio-wght.ttf?inline";
import tinosBold from "../fonts/Tinos-Bold.ttf?inline";
import tinos from "../fonts/Tinos-Regular.ttf?inline";
import anton from "../fonts/Anton-Regular.ttf?inline";
import archivoBlack from "../fonts/ArchivoBlack-Regular.ttf?inline";
import archivoNarrow from "../fonts/ArchivoNarrow-wght.ttf?inline";
import comicNeueBold from "../fonts/ComicNeue-Bold.ttf?inline";
import pinyon from "../fonts/PinyonScript-Regular.ttf?inline";
import cabin from "../fonts/Cabin-wdth-wght.ttf?inline";
import kalamBold from "../fonts/Kalam-Bold.ttf?inline";
import mulish from "../fonts/Mulish-wght.ttf?inline";
import ptSansBold from "../fonts/PTSans-Bold.ttf?inline";
import ptSans from "../fonts/PTSans-Regular.ttf?inline";
import orbitron from "../fonts/Orbitron-wght.ttf?inline";
import oxanium from "../fonts/Oxanium-wght.ttf?inline";

// Fonts bundled with the renderer (SIL Open Font License, licences next to the files), so a
// template can name a face the render machine does not have. Inlined into the bundle as data
// URLs (`?inline`; remotion.config.ts does the same for webpack): no network, and a text matte
// can embed the same bytes (an SVG image sees no document fonts, only its own data: faces). Approved 2026-11-25 for titles in extra-condensed faces (v19, v25): every installed
// font drew them half again as wide and they spilled across the frame.
// League Gothic is a width-variable font; the schema has no width field, so its narrow widths
// are registered as families of their own (a face pinned to one width is drawn at it).
// Noto Serif Display Condensed (approved 2026-11-26): v6/v13's lyric titles are a condensed
// high-contrast serif that Times and Georgia drew far too wide. One static face (62.5% width,
// SemiBold), Latin-1 only, so it serves every weight a template asks for without faux bold.
// Metric-compatible stand-ins (2026-11-26) under the names templates use, the way Linux font
// configs alias them: identical advance widths, so a title laid out with the Mac font sets the
// same on a render worker or phone that lacks it (it fell back to Noto Sans before). Weights as
// the Mac families ship them: Regular and Bold (a 900 request draws the Bold, as on macOS).
// Closest open look-alikes for the Mac faces with no metric twin, scaled with `sizeAdjust` to
// the Mac face's ink height on the templates' own words (measured 2026-11-26; width after it):
// Anton for Impact (0.85-0.90 of its width), Archivo Black for Arial Black (0.99-1.05),
// Archivo Narrow for Arial Narrow (1.03-1.05), Pinyon Script for Snell Roundhand (0.80-1.20),
// Comic Neue Bold for Chalkboard SE (0.96-1.08, same stroke weight as its Regular), Cabin for
// Gill Sans (0.93-1.01; no open face is closer), PT Sans for Trebuchet MS (1.03), Kalam Bold for
// Marker Felt (1.06-1.19), Mulish for Avenir Next (1.02, though heavier than its Ultra Light).
// Orbitron (2026-12-26): v23's shouted caption is a wide square display face with flat-topped
// A's; of ten open faces drawn beside it this is the nearest. The whole variable file, unchanged.
// Oxanium (2026-12-26): v23's lettering along the road is a heavier, narrower square face with cut
// corners; drawn through the same corner pin its letters cover 0.77 of the reference's ink
// (Orbitron 0.72, six other open faces 0.68-0.78). The whole variable file, unchanged.
// Chrome reads `sizeAdjust` (CSS size-adjust); TypeScript's DOM types do not list it yet.
type Descriptors = FontFaceDescriptors & { sizeAdjust?: string };

export const BUNDLED_FONTS: { family: string; src: string; descriptors: Descriptors }[] = [
  { family: "League Gothic", src: leagueGothic, descriptors: { stretch: "75% 100%" } },
  { family: "League Gothic Semi Condensed", src: leagueGothic, descriptors: { stretch: "87.5%" } },
  { family: "League Gothic Condensed", src: leagueGothic, descriptors: { stretch: "75%" } },
  { family: "Noto Serif Display Condensed", src: notoSerifCondensed, descriptors: { weight: "100 900" } },
  { family: "Arial", src: arimo, descriptors: { weight: "400 700" } }, // Arimo
  { family: "Georgia", src: gelasio, descriptors: { weight: "400 700" } }, // Gelasio
  { family: "Times New Roman", src: tinos, descriptors: { weight: "400" } }, // Tinos
  { family: "Times New Roman", src: tinosBold, descriptors: { weight: "700" } },
  { family: "Courier New", src: cousine, descriptors: { weight: "400" } }, // Cousine
  { family: "Impact", src: anton, descriptors: { weight: "100 900", sizeAdjust: "94.3%" } },
  { family: "Arial Black", src: archivoBlack, descriptors: { weight: "100 900", sizeAdjust: "105%" } },
  { family: "Arial Narrow", src: archivoNarrow, descriptors: { weight: "400 700", sizeAdjust: "103.5%" } },
  { family: "Snell Roundhand", src: pinyon, descriptors: { weight: "100 500", sizeAdjust: "91.9%" } },
  { family: "Snell Roundhand", src: pinyon, descriptors: { weight: "600 900", sizeAdjust: "93.5%" } },
  { family: "Chalkboard SE", src: comicNeueBold, descriptors: { weight: "100 500", sizeAdjust: "106.6%" } },
  { family: "Chalkboard SE", src: comicNeueBold, descriptors: { weight: "600 900", sizeAdjust: "113.9%" } },
  { family: "Gill Sans", src: cabin, descriptors: { weight: "400 700", sizeAdjust: "96.6%" } },
  { family: "Trebuchet MS", src: ptSans, descriptors: { weight: "400", sizeAdjust: "104.9%" } },
  { family: "Trebuchet MS", src: ptSansBold, descriptors: { weight: "700", sizeAdjust: "104.9%" } },
  { family: "Marker Felt", src: kalamBold, descriptors: { weight: "100 900", sizeAdjust: "114.9%" } },
  { family: "Avenir Next", src: mulish, descriptors: { weight: "200 900", sizeAdjust: "103.4%" } },
  { family: "Orbitron", src: orbitron, descriptors: { weight: "400 900" } },
  { family: "Oxanium", src: oxanium, descriptors: { weight: "200 800" } },
];

const CSS_NAME = { weight: "font-weight", stretch: "font-stretch", sizeAdjust: "size-adjust" } as const;
const faceCss = new Map<string, string>();

/** The bundled faces of `family` as @font-face rules (same files and descriptors as the faces
 * `loadBundledFonts` registers), or "" when it is not bundled. For text drawn where the
 * document's fonts are not visible: a matte's SVG image. */
export function fontFaceCss(family: string): string {
  let css = faceCss.get(family);
  if (css === undefined) {
    css = BUNDLED_FONTS.filter((f) => f.family === family)
      .map(({ src, descriptors: d }) => {
        const rest = (Object.keys(CSS_NAME) as (keyof typeof CSS_NAME)[]).map((k) => (d[k] ? `;${CSS_NAME[k]}:${d[k]}` : ""));
        return `@font-face{font-family:"${family}";src:url("${src}")${rest.join("")}}`;
      })
      .join("");
    faceCss.set(family, css);
  }
  return css;
}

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
