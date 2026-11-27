import shutil
import subprocess
from pathlib import Path

import pytest

from copycut_analyzer.config import AnalyzerConfig
from copycut_analyzer.ingest import audio_command, ingest, proxy_command, reference_for_analysis
from copycut_analyzer.run import analyze
from copycut_media import MediaLimits

needs_ffmpeg = pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="FFmpeg"
)


def test_proxy_is_720p_cfr_without_metadata() -> None:
    cmd = proxy_command(Path("in.mov"), Path("out.mp4"), fps=30)
    vf = cmd[cmd.index("-vf") + 1]
    assert "scale=-2:720" in vf and "fps=30" in vf and "lanczos" in vf
    assert cmd[cmd.index("-fps_mode") + 1] == "cfr"
    assert cmd[cmd.index("-map_metadata") + 1] == "-1"
    assert "-an" in cmd


def test_audio_extract_strips_metadata() -> None:
    cmd = audio_command(Path("in.mov"), Path("a.wav"))
    assert cmd[cmd.index("-map_metadata") + 1] == "-1"
    assert cmd[cmd.index("-ac") + 1] == "1"


def _reel(path: Path, rate: str, seconds: int) -> Path:
    """`seconds` flat-colour shots of one second each, with a soundtrack."""
    colours = ("0xAA3322", "0x2255AA", "0x33AA55", "0xAAAA22")[:seconds]
    shots = "".join(
        f"color=c={colour}:s=128x128:r={rate}:d=1[s{i}];" for i, colour in enumerate(colours)
    )
    graph = shots + "".join(f"[s{i}]" for i in range(seconds)) + f"concat=n={seconds}[out]"
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"sine=duration={seconds}",
            "-filter_complex", graph, "-map", "[out]", "-map", "0:a", "-c:v", "libx264",
            "-pix_fmt", "yuv420p", "-c:a", "aac", str(path),
        ],
        check=True,
        timeout=60,
    )  # fmt: skip
    return path


@needs_ffmpeg
def test_reference_normalizes_a_drifting_frame_rate_and_keeps_audio(tmp_path: Path) -> None:
    source = _reel(tmp_path / "source.mp4", "29", 3)  # 3 frames short of 30 fps by its end
    with reference_for_analysis(source, 1.0) as prepared:
        result = ingest(prepared, MediaLimits.load())
        assert result.fps == 30
        assert result.audio_codec == "aac"
    assert source.is_file()
    assert not prepared.exists()


@needs_ffmpeg
def test_reference_within_a_frame_of_the_grid_keeps_its_frames(tmp_path: Path) -> None:
    source = _reel(tmp_path / "source.mp4", "30000/1001", 3)  # 0.09 frames by its end
    with reference_for_analysis(source, 1.0) as prepared:
        assert prepared == source


@needs_ffmpeg
def test_cuts_of_a_drifting_reference_are_timed_in_real_time(tmp_path: Path) -> None:
    """Counted at 30, a 29 fps reference's cuts at 1 s, 2 s and 3 s are frames 29, 58 and 87:
    967, 1933 and 2900 ms, ahead of the soundtrack."""
    template = analyze(_reel(tmp_path / "reel.mp4", "29", 4), "generated", AnalyzerConfig.load())
    clips = [la for la in template["layers"] if la["type"] == "video_region"]
    assert [la["startMs"] for la in clips] == [0, 1000, 2000, 3000]
    assert template["meta"]["fps"] == 30
