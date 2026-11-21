import shutil
import subprocess
from pathlib import Path

import pytest

from copycut_analyzer.ingest import audio_command, ingest, proxy_command, reference_for_analysis
from copycut_media import MediaLimits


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


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="FFmpeg")
def test_reference_normalizes_unsupported_frame_rate_and_keeps_audio(tmp_path: Path) -> None:
    source = tmp_path / "source.mp4"
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=128x128:r=29:d=1",
            "-f", "lavfi", "-i", "sine=duration=1", "-c:v", "libx264", "-c:a", "aac",
            str(source),
        ],
        check=True,
        timeout=30,
    )  # fmt: skip
    with reference_for_analysis(source) as prepared:
        result = ingest(prepared, MediaLimits.load())
        assert result.fps == 30
        assert result.audio_codec == "aac"
    assert source.is_file()
    assert not prepared.exists()
