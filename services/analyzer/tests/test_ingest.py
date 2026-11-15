from pathlib import Path

from aurashot_analyzer.ingest import audio_command, proxy_command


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
