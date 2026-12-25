from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from copycut_media.final_render import (
    _tone_map,
    frame_count,
    media_path,
    output_size,
    prepare_media,
)
from copycut_media.probe import ProbeResult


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
        media_path(tmp_path, "../outside.mp4")
    with pytest.raises(ValueError):
        media_path(tmp_path, "https://example.invalid/video.mp4")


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
        "copycut_media.final_render.probe",
        lambda path, _limits: _probe("hlg" if path.name == "hdr.mov" else "none"),
    )
    calls: list[tuple[Path, Path, str]] = []
    monkeypatch.setattr(
        "copycut_media.final_render._tone_map",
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


def test_a_failed_render_is_retried_once_then_given_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The render is a pure function of the project, so one retry is safe (a stalled 4K frame
    failed a whole trip Reel); a second failure is reported, never hidden."""
    from copycut_media import final_render

    project: dict[str, Any] = {"meta": {"width": 1080, "height": 1920, "fps": 30,
                                        "durationMs": 1000}, "assets": []}  # fmt: skip
    monkeypatch.setattr(final_render, "prepare_media", lambda *_: 0)
    calls: list[list[str]] = []

    def flaky(cmd: list[str], **_: Any) -> None:
        calls.append(cmd)
        if len(calls) == 1:
            raise subprocess.CalledProcessError(1, cmd)
        Path(cmd[4]).write_bytes(b"mp4")  # the renderer's output path

    monkeypatch.setattr(final_render.subprocess, "run", flaky)
    out = tmp_path / "out.mp4"
    final_render.render(project, tmp_path, out, tmp_path)
    assert len(calls) == 2 and out.read_bytes() == b"mp4"
    assert any(a.startswith("--timeout=") for a in calls[0])

    def broken(cmd: list[str], **_: Any) -> None:
        raise subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr(final_render.subprocess, "run", broken)
    with pytest.raises(subprocess.CalledProcessError):
        final_render.render(project, tmp_path, tmp_path / "again.mp4", tmp_path)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_matte_sequence_stages_only_declared_grayscale_frames(tmp_path: Path) -> None:
    media = tmp_path / "source"
    matte = media / "subject"
    matte.mkdir(parents=True)
    frame = matte / "000000.png"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=white:s=32x32",
         "-vf", "format=gray", "-frames:v", "1", str(frame)],
        check=True,
    )  # fmt: skip
    (matte / "extra.txt").write_text("not staged")
    public = tmp_path / "public"
    project = {"assets": [{"uri": "subject", "matteFrames": {"count": 1}}]}
    assert prepare_media(project, media, public) == 0
    assert (public / "subject/000000.png").read_bytes() == frame.read_bytes()
    assert not (public / "subject/extra.txt").exists()


@pytest.mark.parametrize("escaped", [False, True])
def test_missing_or_outside_matte_frame_is_not_staged(tmp_path: Path, escaped: bool) -> None:
    media = tmp_path / "source"
    matte = media / "subject"
    matte.mkdir(parents=True)
    if escaped:
        outside = tmp_path / "outside.png"
        outside.write_bytes(b"x")
        (matte / "000000.png").symlink_to(outside)
    with pytest.raises(ValueError, match="asset media is unavailable"):
        prepare_media(
            {"assets": [{"uri": "subject", "matteFrames": {"count": 1}}]},
            media,
            tmp_path / "public",
        )


def test_declared_matte_without_media_is_not_silently_ignored(tmp_path: Path) -> None:
    project = {"assets": [{"matteFrames": {"count": 1}}]}
    with pytest.raises(ValueError, match="invalid matte sequence"):
        prepare_media(project, tmp_path, tmp_path / "public")


def test_preview_keeps_the_composition_and_staging_shared_with_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    from copycut_media import final_render

    doc = {"meta": {"width": 1918, "height": 1080, "fps": 30, "durationMs": 900}, "assets": []}
    stage_calls: list[Path] = []
    calls: list[tuple[list[str], dict[str, Any]]] = []

    def stage(project: dict[str, Any], media: Path, public: Path) -> int:
        assert project == doc
        assert media == tmp_path and public.is_dir()
        stage_calls.append(public)
        return 0

    def invoke(cmd: list[str], **_: Any) -> None:
        props = Path(next(a.split("=", 1)[1] for a in cmd if a.startswith("--props=")))
        calls.append((cmd, json.loads(props.read_text())))
        Path(cmd[4]).write_bytes(b"mp4")

    monkeypatch.setattr(final_render, "prepare_media", stage)
    monkeypatch.setattr(final_render.subprocess, "run", invoke)
    final_render.render(doc, tmp_path, tmp_path / "preview.mp4", tmp_path, preview=True)
    final_render.render(doc, tmp_path, tmp_path / "delivery.mp4", tmp_path)
    final_render.render(doc, tmp_path, tmp_path / "overlay.mov", tmp_path, overlay=True)
    preview, delivery, overlay = [cmd for cmd, _ in calls]
    assert len(stage_calls) == 3
    assert calls[0][1] == calls[1][1] == {"project": doc, "overlay": False}
    assert calls[2][1] == {"project": doc, "overlay": True}
    assert {"--scale=0.5", "--codec=h264", "--crf=22"} <= set(preview)
    assert {
        "--codec=h264", "--crf=16", "--pixel-format=yuv420p",
        "--color-space=bt709", "--x264-preset=slow", "--concurrency=1",
    } <= set(delivery)  # fmt: skip
    assert "--codec=prores" in overlay
    assert "--prores-profile=4444" in overlay
    assert "--pixel-format=yuva444p10le" in overlay
    assert not any(a.startswith("--scale") for a in delivery + overlay)


def test_preview_rejects_overlay_and_non_mp4(tmp_path: Path) -> None:
    from copycut_media import final_render

    with pytest.raises(ValueError, match="transparent overlay"):
        final_render.render(
            {}, tmp_path, tmp_path / "out.mp4", tmp_path, overlay=True, preview=True
        )
    with pytest.raises(ValueError, match="must be an MP4"):
        final_render.render({}, tmp_path, tmp_path / "out.mov", tmp_path, preview=True)
