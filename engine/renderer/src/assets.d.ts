// Bundled font files resolve to their URL inside the render bundle (webpack asset).
declare module "*.ttf" {
  const src: string;
  export default src;
}
