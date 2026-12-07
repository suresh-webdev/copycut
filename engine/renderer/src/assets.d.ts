// Bundled font files are inlined: the import is the file as a data: URL (remotion.config.ts).
declare module "*.ttf?inline" {
  const src: string;
  export default src;
}
