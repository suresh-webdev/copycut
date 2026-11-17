import json
import xml.etree.ElementTree as ET
import zipfile
from fractions import Fraction
from pathlib import Path
from typing import Any

import opentimelineio as otio
import pytest

from aurashot_exporter import package
from aurashot_exporter.timecode import ms_to_frame
from aurashot_exporter.timeline import build_timeline, exports_as_clip, write_timelines
from aurashot_schema.validate import check_project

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
        layer = layers[clip.metadata["aurashot"]["layerId"]]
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
        zs = {
            layers[c.metadata["aurashot"]["layerId"]].get("zIndex", 0) for c in track.find_clips()
        }
        assert len(zs) == 1  # a track holds one zIndex
        assert zs.pop() >= last_z
        last_z = max(
            last_z,
            *(
                layers[c.metadata["aurashot"]["layerId"]].get("zIndex", 0)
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
