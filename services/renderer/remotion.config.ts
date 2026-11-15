// Render settings for the quality bar (CLAUDE.md §6): H.264 High, high bitrate, encode once.
// HDR → SDR tone-mapping happens BEFORE rendering (FFmpeg, in the media worker), not here.
import { Config } from "@remotion/cli/config";

Config.setVideoImageFormat("png"); // lossless intermediate frames → single final encode
Config.setCodec("h264");
Config.setCrf(14);
Config.setPixelFormat("yuv420p");
Config.setColorSpace("bt709");
Config.setOverwriteOutput(true);
