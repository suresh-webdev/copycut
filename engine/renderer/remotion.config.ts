// Render settings for the quality bar (CLAUDE.md §6): H.264 High, high bitrate, encode once.
// HDR → SDR tone-mapping happens BEFORE rendering (FFmpeg, in the media worker), not here.
import { Config } from "@remotion/cli/config";

Config.setVideoImageFormat("png"); // lossless intermediate frames → single final encode
Config.setCodec("h264");
Config.setCrf(14);
Config.setPixelFormat("yuv420p");
Config.setColorSpace("bt709");
Config.setOverwriteOutput(true);
// Bundled fonts are inlined as data URLs, not emitted as files: a text matte is an SVG image,
// which can only load a font from a data: URL, and it must draw with the same bytes as the
// document's FontFace (src/lib/fonts.ts).
Config.overrideWebpackConfig((config) => ({
  ...config,
  module: {
    ...config.module,
    rules: (config.module?.rules ?? []).map((rule) =>
      rule && typeof rule === "object" && rule.test instanceof RegExp && rule.test.test("x.ttf")
        ? { ...rule, type: "asset/inline" }
        : rule,
    ),
  },
}));
