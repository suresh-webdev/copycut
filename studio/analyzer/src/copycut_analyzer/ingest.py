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
def reference_for_analysis(src: Path, max_drift_frames: float) -> Iterator[Path]:
    """Give all analysis stages the same frame grid and keep the original soundtrack.

    A template runs at a whole rate: its times are frame / rate, while its beats are the
    soundtrack's real ms. A reference whose frames, counted at that rate, end within
    `max_drift_frames` of their real time (30.0017 fps, or a short 29.97 one) keeps its frame
    numbers, which is how the hand keys time a 29.97 fps reference. Any other (v10: 29.79 fps,
    2.3 frames by its end) is resampled: each frame goes to the grid frame nearest its time."""
    info = ingest(src, MediaLimits.load())
    fps = info.fps
    if fps is None:
        yield src
        return
    rate = min(TEMPLATE_RATES, key=lambda allowed: abs(allowed - fps))
    if abs(fps - rate) * (info.duration_ms or 0) / 1000 <= max_drift_frames:
        yield src
        return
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
