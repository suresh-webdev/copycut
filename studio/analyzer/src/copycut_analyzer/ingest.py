"""Step 1 of reference analysis (CLAUDE.md §5.1): probe, validate limits, build working proxy."""

from __future__ import annotations

import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from copycut_media import MediaLimits, MediaRejected, ProbeResult, probe

PROXY_HEIGHT = 720  # analysis proxy; never used for final render
TEMPLATE_RATES = (24, 25, 30, 50, 60)


@contextmanager
def reference_for_analysis(src: Path) -> Iterator[Path]:
    """Give all analysis stages the same frame grid and keep the original soundtrack."""
    fps = ingest(src, MediaLimits.load()).fps
    if fps is None or fps in TEMPLATE_RATES:
        yield src
        return
    rate = min(TEMPLATE_RATES, key=lambda allowed: abs(allowed - fps))
    with tempfile.TemporaryDirectory(prefix="copycut-reference-") as folder:
        normalized = Path(folder) / "reference.mkv"
        subprocess.run(
            [
                "ffmpeg", "-nostdin", "-v", "error", "-i", str(src),
                "-map", "0:v:0", "-map", "0:a:0?", "-map_metadata", "-1",
                "-vf", f"fps={rate}", "-c:v", "libx264", "-preset", "veryfast",
                "-crf", "16", "-c:a", "copy", str(normalized),
            ],
            check=True,
            timeout=180,
        )  # fmt: skip
        yield normalized


def proxy_command(src: Path, dst: Path, fps: int, ffmpeg_bin: str = "ffmpeg") -> list[str]:
    """ffmpeg args for a 720p constant-frame-rate analysis proxy (+ strip all metadata)."""
    return [
        ffmpeg_bin, "-nostdin", "-v", "error", "-y",
        "-i", str(src),
        "-map", "0:v:0", "-map_metadata", "-1",
        "-vf", f"scale=-2:{PROXY_HEIGHT}:flags=lanczos,fps={fps}",
        "-fps_mode", "cfr",
        "-c:v", "libx264", "-crf", "18", "-preset", "veryfast", "-pix_fmt", "yuv420p",
        "-an", str(dst),
    ]  # fmt: skip


def audio_command(src: Path, dst: Path, ffmpeg_bin: str = "ffmpeg") -> list[str]:
    """Extract mono 22.05 kHz WAV for beat/onset analysis."""
    return [
        ffmpeg_bin, "-nostdin", "-v", "error", "-y",
        "-i", str(src), "-map", "0:a:0", "-map_metadata", "-1",
        "-ac", "1", "-ar", "22050", "-c:a", "pcm_s16le", str(dst),
    ]  # fmt: skip


def ingest(src: Path, limits: MediaLimits) -> ProbeResult:
    result = probe(src, limits)
    if result.kind != "video":
        raise MediaRejected("NOT_VIDEO", "reference must be a video")
    return result
