import { staticFile } from "remotion";

/**
 * Asset `uri` → something Remotion can load. http(s) URLs (signed storage URLs in production)
 * pass through; anything else is a path inside the public dir (`--public-dir`), used for local
 * renders so no media server is needed.
 */
export function mediaSrc(uri: string): string {
  return /^https?:\/\//.test(uri) ? uri : staticFile(uri);
}
