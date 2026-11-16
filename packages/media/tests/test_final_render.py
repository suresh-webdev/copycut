from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from aurashot_media.final_render import (
    OUTPUT_SIZES,
    _media_path,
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


def test_delivery_output_sizes() -> None:
    assert {(1080, 1920), (1920, 1080), (1080, 1080), (1080, 1350)} == OUTPUT_SIZES
    assert output_size({"meta": {"width": 1920, "height": 1080}}) == (1920, 1080)
    with pytest.raises(ValueError):
        output_size({"meta": {"width": 2048, "height": 858}})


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
