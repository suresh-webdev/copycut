# packages/media — gate for untrusted media

Every uploaded file is untrusted (root CLAUDE.md §10). This package probes a file with ffprobe
and enforces limits BEFORE anything decodes or transcodes it.

## Files

| Path | Role |
|---|---|
| `src/aurashot_media/probe.py` | `probe(path, limits)` → `ProbeResult`; raises `MediaRejected(code, message)`. `interpret()` is the pure part (ffprobe JSON → result) and is what tests exercise. |
| `src/aurashot_media/limits.py` | `MediaLimits.load()` reads the TOML below. |
| `src/aurashot_media/media_limits.toml` | Size, duration, dimension limits and codec/container allow-lists, each with its reason. |
| `tests/test_probe.py` | Tests on canned ffprobe JSON (no media files needed). |

## Rules

- Only `MediaRejected.code` is safe to log; messages and paths are not. Callers log asset ids.
- Limits live in the TOML, never at call sites. Loosening one needs a recorded reason.
- Size is checked before ffprobe even opens the file.
- HDR detection: `arib-std-b67` → `hlg`, `smpte2084` → `pq`; renders must tone-map these first.
- Runs only inside sandboxed, network-isolated workers. No network imports here.
- ffprobe calls use an argv list with a timeout; never build shell strings.
