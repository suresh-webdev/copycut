from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from aurashot_media.final_render import (
    _media_path,
    _tone_map,
    frame_count,
    output_size,
    prepare_media,
)
from aurashot_media.probe import ProbeResult


def _probe(hdr: str) -> ProbeResult:
    return ProbeResult(
        container="mov",
        kind="video",
        duration_ms=1000,
        width=1080,
        height=1920,
        fps=30.0,
        video_codec="hevc",
        audio_codec=None,
        pix_fmt="yuv420p10le",
        color_transfer="arib-std-b67" if hdr == "hlg" else "bt709",
        hdr=hdr,
        size_bytes=1,
    )


def test_frame_count_rounds_half_up() -> None:
    assert frame_count(21_800, 30) == 654
    assert frame_count(50, 25) == 1


def test_output_size_keeps_the_template_ratio() -> None:
    for size in [(1080, 1920), (1920, 1080), (1080, 1080), (1080, 1350), (1440, 1080)]:
        assert output_size({"meta": {"width": size[0], "height": size[1]}}) == size
    for bad in [(720, 1280), (2048, 858), (1080, 1921)]:
        with pytest.raises(ValueError):
            output_size({"meta": {"width": bad[0], "height": bad[1]}})


def test_media_path_rejects_escape(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        _media_path(tmp_path, "../outside.mp4")
    with pytest.raises(ValueError):
        _media_path(tmp_path, "https://example.invalid/video.mp4")


def test_prepare_media_tone_maps_only_detected_hdr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = tmp_path / "media"
    public = tmp_path / "public"
    media.mkdir()
    public.mkdir()
    (media / "hdr.mov").write_bytes(b"h")
    (media / "sdr.mov").write_bytes(b"s")
    project: dict[str, Any] = {
        "assets": [
            {"id": "a", "kind": "video", "uri": "hdr.mov", "hdr": "none"},
            {"id": "b", "kind": "video", "uri": "sdr.mov", "hdr": "hlg"},
        ]
    }
    monkeypatch.setattr(
        "aurashot_media.final_render.probe",
        lambda path, _limits: _probe("hlg" if path.name == "hdr.mov" else "none"),
    )
    calls: list[tuple[Path, Path, str]] = []
    monkeypatch.setattr(
        "aurashot_media.final_render._tone_map",
        lambda source, destination, hdr: calls.append((source, destination, hdr)),
    )

    assert prepare_media(project, media, public) == 1
    assert calls[0][2] == "hlg"
    assert project["assets"][0]["uri"] == "tone-mapped/asset-0.mp4"
    assert project["assets"][0]["hdr"] == "none"
    assert (public / "sdr.mov").read_bytes() == b"s"


# Real FFmpeg run: mocking _tone_map hid a filter chain that garbled every HDR clip.
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
@pytest.mark.parametrize(
    ("hdr", "trc", "levels"),
    [
        # code value → expected 8-bit full-range grey (BT.2408: 203-nit white, 26-nit mid grey)
        ("hlg", "arib-std-b67", {0.38: 108, 0.75: 245, 1.0: 255}),
        ("pq", "smpte2084", {0.51: 190, 0.58: 244, 0.75: 255}),
    ],
)
def test_tone_map_hits_reference_levels(
    tmp_path: Path, hdr: str, trc: str, levels: dict[float, int]
) -> None:
    width = 256
    source = tmp_path / "ramp.mov"
    subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi",
         "-i", f"nullsrc=s={width}x16:d=0.1,format=yuv444p10le,geq=lum='64+X/W*876':cb=512:cr=512",
         "-c:v", "libx265", "-x265-params", "lossless=1:log-level=error",
         "-color_primaries", "bt2020", "-color_trc", trc, "-colorspace", "bt2020nc", str(source)],
        check=True,
    )  # fmt: skip
    out = tmp_path / "sdr.mp4"
    _tone_map(source, out, hdr)
    gray = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-i", str(out), "-frames:v", "1",
         "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        check=True, capture_output=True,
    ).stdout  # fmt: skip
    row = gray[8 * width : 9 * width]
    for code, expected in levels.items():
        assert abs(row[round(code * (width - 1))] - expected) <= 4, (code, expected)
