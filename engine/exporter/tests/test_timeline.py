import json
import xml.etree.ElementTree as ET
import zipfile
from fractions import Fraction
from pathlib import Path
from typing import Any

import opentimelineio as otio
import pytest

from copycut_exporter import package
from copycut_exporter.timecode import ms_to_frame
from copycut_exporter.timeline import (
    Framing,
    build_timeline,
    exports_as_clip,
    framing,
    write_timelines,
)
from copycut_schema.validate import check_project

# The FCPXML adapter's reader triggers an ElementTree deprecation; not our code.
pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")

TEMPLATE = Path(__file__).parents[3] / "templates/himachal_v1.json"
FPS = 30


@pytest.fixture
def project() -> dict[str, Any]:
    """Himachal with every non-cut-out slot filled from two clips, cursor-advancing in/out."""
    doc: dict[str, Any] = json.loads(TEMPLATE.read_text("utf-8"))
    doc["kind"] = "project"
    doc["assets"] = [
        {
            "id": "clip_01",
            "kind": "video",
            "durationMs": 600_000,
            "width": 1080,
            "height": 1920,
            "fps": 30.0,
            "uri": "clip_01.mp4",
        },
        {
            "id": "clip_02",
            "kind": "video",
            "durationMs": 600_000,
            "width": 1920,
            "height": 1080,
            "fps": 29.97,
            "uri": "sub/clip_02.mov",
        },
        {"id": "song", "kind": "audio", "durationMs": 30_000, "uri": "song.m4a"},
    ]
    doc["music"]["assetId"] = "song"
    cursor = 1234
    for i, layer in enumerate(la for la in doc["layers"] if la["type"] == "video_region"):
        if "cutout" in layer:
            continue
        length = layer["endMs"] - layer["startMs"]
        asset = ("clip_01", "clip_02")[i % 2]
        layer["slot"]["source"] = {"assetId": asset, "inMs": cursor, "outMs": cursor + length}
        cursor += length + 77
    assert check_project(doc) == []
    return doc


def _clips(timeline: otio.schema.Timeline) -> list[otio.schema.Clip]:
    return [c for t in timeline.video_tracks() if t.name.startswith("V") for c in t.find_clips()]


def _frames(t: otio.opentime.RationalTime) -> int:
    return round(t.rescaled_to(FPS).value)  # to_frames() truncates; files may store 29.97 times


def _timing(clip: otio.schema.Clip) -> tuple[str, int, int, int]:
    placed = clip.range_in_parent()
    return (
        clip.name,
        _frames(placed.start_time),
        _frames(placed.duration),
        _frames(clip.source_range.start_time),
    )


def test_one_clip_per_filled_slot_with_exact_frames(project: dict[str, Any]) -> None:
    timeline = build_timeline(project)
    clips = _clips(timeline)
    layers = {la["id"]: la for la in project["layers"]}
    expected = [la for la in project["layers"] if exports_as_clip(la)]
    assert len(clips) == len(expected) == 76
    for clip in clips:
        layer = layers[clip.metadata["copycut"]["layerId"]]
        start = ms_to_frame(layer["startMs"], FPS)
        name, at, length, in_frame = _timing(clip)
        assert name == layer["slot"]["slotId"]
        assert at == start
        assert length == ms_to_frame(layer["endMs"], FPS) - start
        assert in_frame == ms_to_frame(layer["slot"]["source"]["inMs"], FPS)


def test_tracks_never_overlap_and_follow_zindex(project: dict[str, Any]) -> None:
    timeline = build_timeline(project)
    layers = {la["id"]: la for la in project["layers"]}
    last_z = -1
    for track in timeline.video_tracks():
        if not track.name.startswith("V"):
            continue
        zs = {layers[c.metadata["copycut"]["layerId"]].get("zIndex", 0) for c in track.find_clips()}
        assert len(zs) == 1  # a track holds one zIndex
        assert zs.pop() >= last_z
        last_z = max(
            last_z,
            *(
                layers[c.metadata["copycut"]["layerId"]].get("zIndex", 0)
                for c in track.find_clips()
            ),
        )
    assert timeline.video_tracks()[-1].name == "Overlay"


def test_overlay_spans_timeline_and_carries_beat_markers(project: dict[str, Any]) -> None:
    timeline = build_timeline(project)
    overlay = timeline.video_tracks()[-1].find_clips()[0]
    assert overlay.media_reference.target_url == "overlays/overlay.mov"
    assert _frames(overlay.duration()) == ms_to_frame(project["meta"]["durationMs"], FPS)
    music = project["music"]
    assert len(overlay.markers) == len(music["beatsMs"]) + len(music.get("sections", []))
    frames = sorted(_frames(m.marked_range.start_time) for m in overlay.markers)
    times = music["beatsMs"] + [s["startMs"] for s in music.get("sections", [])]
    assert frames == sorted(ms_to_frame(ms, FPS) for ms in times)
    assert all(m.color != otio.schema.MarkerColor.RED for m in overlay.markers)  # red = FCP to-do


def test_music_on_audio_track_and_media_paths_relative(project: dict[str, Any]) -> None:
    timeline = build_timeline(project)
    (audio,) = timeline.audio_tracks()
    (music,) = audio.find_clips()
    assert music.media_reference.target_url == "media/song.m4a"
    for clip in timeline.find_clips():
        url = clip.media_reference.target_url
        assert not url.startswith("/") and ".." not in url and "://" not in url


@pytest.mark.parametrize(
    "adapter, name", [("fcp_xml", "timeline.xml"), ("otio_json", "timeline.otio")]
)
def test_written_files_round_trip(
    project: dict[str, Any], tmp_path: Path, adapter: str, name: str
) -> None:
    timeline = build_timeline(project)
    write_timelines(timeline, tmp_path, 1080, 1920)
    back = otio.adapters.read_from_file(str(tmp_path / name), adapter_name=adapter)
    want = sorted(_timing(c) for c in _clips(timeline))
    got = sorted(_timing(c) for c in back.find_clips() if c.name.startswith("shot_"))
    assert got == want


def _seconds(value: str | None) -> Fraction:
    return Fraction(value.removesuffix("s")) if value else Fraction(0)


def test_fcpxml_times_are_exact(project: dict[str, Any], tmp_path: Path) -> None:
    # Parsed by hand: the adapter's reader truncates float seconds (973/30 s → frame 972), so
    # it cannot check frame exactness. Connected clips are timed against their parent.
    timeline = build_timeline(project)
    write_timelines(timeline, tmp_path, 1080, 1920)
    spine = ET.parse(tmp_path / "timeline.fcpxml").getroot().find(".//spine")  # noqa: S314
    assert spine is not None
    got = []
    for parent in spine:
        base = _seconds(parent.get("offset")) - _seconds(parent.get("start"))
        for clip in [parent, *parent.findall("clip")]:
            name = clip.get("name", "")
            if not name.startswith("shot_"):
                continue
            at = _seconds(clip.get("offset")) + (base if clip is not parent else 0)
            frames = [
                at * FPS,
                _seconds(clip.get("duration")) * FPS,
                _seconds(clip.get("start")) * FPS,
            ]
            assert all(f.denominator == 1 for f in frames), name
            got.append((name, *(int(f) for f in frames)))
    assert sorted(got) == sorted(_timing(c) for c in _clips(timeline))
    back = otio.adapters.read_from_file(str(tmp_path / "timeline.fcpxml"), adapter_name="fcpx_xml")
    assert len([c for c in back.find_clips() if c.name.startswith("shot_")]) == 76


def test_editor_files_declare_vertical_frame(project: dict[str, Any], tmp_path: Path) -> None:
    write_timelines(build_timeline(project), tmp_path, 1080, 1920)
    fcpxml = (tmp_path / "timeline.fcpxml").read_text("utf-8")
    assert fcpxml.startswith('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>')
    assert 'width="1080"' in fcpxml and 'height="1920"' in fcpxml
    assert fcpxml.count("<marker ") == len(project["music"]["beatsMs"]) + len(
        project["music"]["sections"]
    )
    fcp7 = (tmp_path / "timeline.xml").read_text("utf-8")
    assert "<width>1080</width>" in fcp7 and "<height>1920</height>" in fcp7


def test_overlay_project_keeps_only_overlay_media(project: dict[str, Any]) -> None:
    pruned = package.overlay_project(project)
    assert pruned["assets"] == []  # every filled slot is a clip; cut-outs are empty
    assert pruned["music"]["assetId"] is None
    assert project["music"]["assetId"] == "song"  # input untouched


def test_text_sheet_lists_every_text_layer(project: dict[str, Any]) -> None:
    sheet = package.text_sheet(project)
    for layer in (la for la in project["layers"] if la["type"] == "text"):
        assert layer["text"] in sheet
    assert "00:00:03:29" in sheet  # title_main starts at 3967 ms → frame 119


def test_package_zip_layout(
    project: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = tmp_path / "media"
    (media / "sub").mkdir(parents=True)
    for uri in ("clip_01.mp4", "sub/clip_02.mov", "song.m4a", "unused.mp4"):
        (media / uri).write_bytes(b"x")
    project["assets"].append(
        {"id": "unused", "kind": "video", "durationMs": 1000, "uri": "unused.mp4"}
    )

    def fake_render(
        doc: dict[str, Any], media_dir: Path, output: Path, renderer: Path, overlay: bool = False
    ) -> None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b"overlay" if overlay else b"mp4")

    monkeypatch.setattr(package, "render", fake_render)
    out = tmp_path / "out" / "package.zip"
    package.build_package(project, media, out, tmp_path)
    names = set(zipfile.ZipFile(out).namelist())
    assert names == {
        "timeline.fcpxml",
        "timeline.xml",
        "timeline.otio",
        "overlays/overlay.mov",
        "media/clip_01.mp4",
        "media/sub/clip_02.mov",
        "media/song.m4a",
        "text.txt",
        "project.json",
        "reference.mp4",
    }
    assert not list(out.parent.glob("*.partial"))


def test_package_refuses_templates(project: dict[str, Any], tmp_path: Path) -> None:
    template = json.loads(TEMPLATE.read_text("utf-8"))
    with pytest.raises(ValueError, match="templates"):
        package.build_package(template, tmp_path, tmp_path / "x.zip", tmp_path)


def _editor_view(f: Framing, sw: int, sh: int, w: int, h: int) -> tuple[float, ...]:
    """Apply an editor's model to a Framing: conform with fit, trim on the conformed image,
    scale about the image centre, move by `position`. Returns (image l,t,r,b, visible l,t,r,b)
    in frame px, y down."""
    s0 = min(w / sw, h / sh)
    cw, ch = sw * s0 * f.scale, sh * s0 * f.scale
    cx, cy = w / 2 + f.x * h / 100, h / 2 - f.y * h / 100
    il, it = cx - cw / 2, cy - ch / 2
    unit = h / 100 * f.scale  # a trim of 1 unit, after scaling
    return (
        il,
        it,
        il + cw,
        it + ch,
        il + f.left * unit,
        it + f.top * unit,
        il + cw - f.right * unit,
        it + ch - f.bottom * unit,
    )


@pytest.mark.parametrize(
    "box, source, crop, fit",
    [
        ((0.0, 0.2891, 1.0, 0.4219), (1080, 1920), None, "cover"),  # hero band, vertical clip
        ((0.1, 0.2, 0.15, 0.6), (1920, 1080), None, "cover"),  # narrow strip, landscape clip
        ((0.1, 0.2, 0.5, 0.3), (1920, 1080), {"x": 0.6, "y": 0.1, "w": 0.3, "h": 0.5}, "cover"),
        ((0.0, 0.0, 1.0, 1.0), (1920, 1080), {"x": 0.2, "y": 0.2, "w": 0.5, "h": 0.5}, "contain"),
    ],
)
def test_framing_matches_renderer_placement(
    box: tuple[float, ...], source: tuple[int, int], crop: dict[str, float] | None, fit: str
) -> None:
    w, h = 1080, 1920
    sw, sh = source
    src: dict[str, Any] = {"assetId": "a", "inMs": 0, "outMs": 1000}
    if crop:
        src["crop"] = crop
    x, y, bw, bh = box
    layer = {
        "geometry": {"keyframes": [{"tMs": 0, "x": x, "y": y, "w": bw, "h": bh}], "fit": fit},
        "slot": {"source": src},
    }
    f = framing(layer, {"width": sw, "height": sh}, w, h)
    assert f is not None
    # Renderer (placeCropped): crop region fitted to the box, centred on the box.
    c = crop or {"x": 0.0, "y": 0.0, "w": 1.0, "h": 1.0}
    pw, ph = bw * w, bh * h
    pick = max if fit == "cover" else min
    s = pick(pw / (c["w"] * sw), ph / (c["h"] * sh))
    left = x * w + pw / 2 - (c["x"] + c["w"] / 2) * sw * s
    top = y * h + ph / 2 - (c["y"] + c["h"] / 2) * sh * s
    image = (left, top, left + sw * s, top + sh * s)
    visible = [
        max(x * w, image[0]),
        max(y * h, image[1]),
        min(x * w + pw, image[2]),
        min(y * h + ph, image[3]),
    ]
    if fit == "contain":
        visible = [
            max(visible[0], left + c["x"] * sw * s),
            max(visible[1], top + c["y"] * sh * s),
            min(visible[2], left + (c["x"] + c["w"]) * sw * s),
            min(visible[3], top + (c["y"] + c["h"]) * sh * s),
        ]
    got = _editor_view(f, sw, sh, w, h)
    assert got == pytest.approx((*image, *visible), abs=1e-6)
    assert min(f.left, f.right, f.top, f.bottom) >= -1e-9


def test_fcpxml_carries_each_clips_framing(project: dict[str, Any], tmp_path: Path) -> None:
    write_timelines(build_timeline(project), tmp_path, 1080, 1920)
    root = ET.parse(tmp_path / "timeline.fcpxml").getroot()  # noqa: S314
    shots = [c for c in root.iter("clip") if c.get("name", "").startswith("shot_")]
    assert len(shots) == 76
    for clip in shots:
        tags = [child.tag for child in clip][:3]
        assert tags == ["adjust-crop", "adjust-conform", "adjust-transform"], clip.get("name")
    hero = next(c for c in shots if c.get("name") == "shot_01")
    transform = hero.find("adjust-transform")
    assert transform is not None
    # clip_01 is 1080x1920: cover-fit into the full-width hero band keeps it at frame size,
    # centred on the band: centre y = 0.2891 + 0.4219/2 = 0.50005 → 0.005 % of height lower.
    assert transform.get("scale") == "1 1"
    assert transform.get("position") == "0 -0.005"


def test_graded_clip_exports_ungraded_and_is_listed(project: dict[str, Any]) -> None:
    hero = next(la for la in project["layers"] if la["id"] == "hero")
    hero["effects"] = [{"type": "color_grade", "params": {"look": "cinematic", "strength": 0.6}}]
    assert exports_as_clip(hero)
    assert len(_clips(build_timeline(project))) == 76
    sheet = package.text_sheet(project)
    assert "UNGRADED" in sheet and "shot_01  look=cinematic strength=0.6" in sheet
    hero["effects"].append({"type": "silhouette_white"})
    assert not exports_as_clip(hero)


def test_corrected_clip_exports_as_the_original(project: dict[str, Any]) -> None:
    hero = next(la for la in project["layers"] if la["id"] == "hero")
    params = {"gains": [1.0, 1.0, 1.0], "scale": 1.1, "offset": -0.02, "gamma": 0.95}
    hero["effects"] = [{"type": "color_correct", "params": params}]
    assert exports_as_clip(hero)
    assert len(_clips(build_timeline(project))) == 76


def test_music_clip_starts_at_the_music_offset(project: dict[str, Any]) -> None:
    project["music"]["offsetMs"] = 5900
    (music,) = build_timeline(project).audio_tracks()[0].find_clips()
    assert _frames(music.source_range.start_time) == ms_to_frame(5900, FPS)
    # 30 s song from 5.9 s: 24.1 s left, the 21.8 s timeline still fits
    assert _frames(music.source_range.duration) == ms_to_frame(21800, FPS)


def test_a_clip_with_blocks_is_baked_into_the_overlay(project: dict[str, Any]) -> None:
    hero = next(la for la in project["layers"] if la["id"] == "hero")
    hero["tracks"] = {"opacity": [{"tMs": 0, "v": 0}, {"tMs": 300, "v": 1}]}  # a 1.1 fade
    assert exports_as_clip(hero)  # the overlay hole follows the opacity track
    hero["tracks"]["scale"] = [{"tMs": 0, "v": 1.1}, {"tMs": 500, "v": 1}]  # ADR 0003
    assert not exports_as_clip(hero)


def test_a_retimed_clip_is_baked_into_the_overlay(project: dict[str, Any]) -> None:
    hero = next(la for la in project["layers"] if la["id"] == "hero")
    hero["timeMap"] = [{"tMs": 0, "v": 0, "ease": "hold"}, {"tMs": 300, "v": 1}]
    assert not exports_as_clip(hero)
    assert "shot_01" not in {c.name for c in _clips(build_timeline(project))}


def test_stabilization_exports_animated_motion_and_crop(
    project: dict[str, Any], tmp_path: Path
) -> None:
    layer = next(la for la in project["layers"] if exports_as_clip(la))
    source = layer["slot"]["source"]
    source["stabilize"] = {
        "zoom": 1.2,
        "keyframes": [
            {"tMs": 0, "dx": 0, "dy": 0},
            {"tMs": 200, "dx": 0.05, "dy": 0.02},
        ],
    }
    project["schemaVersion"] = "1.1"
    timeline = build_timeline(project)
    clip = next(c for c in _clips(timeline) if c.name == layer["slot"]["slotId"])
    frames = clip.metadata["copycut"]["framingKeys"]
    assert [f["frame"] for f in frames] == [0, 6]
    assert frames[0]["x"] != frames[1]["x"]
    assert frames[0]["left"] != frames[1]["left"]
    fcpx, fcp7, _ = write_timelines(timeline, tmp_path, 1080, 1920)
    tree = ET.parse(fcpx)  # noqa: S314 — local fixture output
    elem = tree.find(f".//clip[@name='{clip.name}']")
    assert elem is not None
    assert len(elem.findall("adjust-transform/param/keyframeAnimation/keyframe")) == 2
    assert len(elem.findall("adjust-crop/trim-rect/param/keyframeAnimation/keyframe")) == 8
    legacy = ET.parse(fcp7)  # noqa: S314 — local fixture output
    assert len(legacy.findall(".//filter/effect/parameter/keyframe")) == 12
