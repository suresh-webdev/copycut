"""Rendering from the pieces the phone uploads (ADR 0005): rebased, checked, nothing guessed."""

from __future__ import annotations

import json
import wave
import zipfile
from pathlib import Path
from typing import Any

import pytest

from copycut_media.probe import MediaRejected
from copycut_media.render_job import rebase, stage_soundtrack, unpack


def _project() -> dict[str, Any]:
    def clip(n: int, asset: str, start: int, end: int, src_in: int) -> dict[str, Any]:
        return {"id": f"c{n}", "type": "video_region", "startMs": start, "endMs": end,
                "slot": {"slotId": f"s{n}", "source": {
                    "assetId": asset, "inMs": src_in, "outMs": src_in + end - start}}}  # fmt: skip

    return {
        "meta": {"fps": 30, "durationMs": 3000},
        "assets": [
            {"id": "clip_01", "kind": "video", "durationMs": 60_000, "uri": "k1"},
            {
                "id": "cut_alpha",
                "kind": "video",
                "durationMs": 500,
                "uri": "a.webm",
                "alpha": True,
                "derivedFrom": {"assetId": "clip_01", "offsetMs": 41_000},
            },
        ],
        "layers": [
            clip(1, "clip_01", 0, 1000, 40_000),
            clip(2, "clip_01", 1000, 2000, 44_000),
            clip(3, "cut_alpha", 0, 500, 0),
        ],
    }


def test_slots_shift_onto_the_uploaded_piece() -> None:
    out = rebase(_project(), {"clip_01": (39_800, "clip_01.mp4", 5_500)})
    srcs = [la["slot"]["source"] for la in out["layers"]]
    assert (srcs[0]["inMs"], srcs[0]["outMs"]) == (200, 1200)
    assert (srcs[1]["inMs"], srcs[1]["outMs"]) == (4200, 5200)
    assert out["assets"][0]["uri"] == "clip_01.mp4" and out["assets"][0]["durationMs"] == 5_500
    assert out["assets"][1]["derivedFrom"]["offsetMs"] == 1_200  # the cut-out stays in sync
    assert _project()["layers"][0]["slot"]["source"]["inMs"] == 40_000  # input untouched


def test_a_piece_that_misses_a_moment_or_a_missing_piece_is_refused() -> None:
    with pytest.raises(ValueError, match="does not cover"):
        rebase(_project(), {"clip_01": (40_500, "clip_01.mp4", 6_000)})  # starts too late
    with pytest.raises(ValueError, match="does not cover"):
        rebase(_project(), {"clip_01": (39_800, "clip_01.mp4", 3_000)})  # ends too early
    with pytest.raises(ValueError, match="no uploaded piece"):
        rebase(_project(), {})


def test_rebase_requires_the_original_colour_window_for_a_matte() -> None:
    project = _project()
    project["assets"][1]["matteFrames"] = {"count": 15, "fps": 30}
    project["layers"] = project["layers"][2:]
    project["layers"][0]["slot"]["source"]["inMs"] = 200

    with pytest.raises(ValueError, match="no uploaded piece"):
        rebase(project, {})
    with pytest.raises(ValueError, match="does not cover the matte"):
        rebase(project, {"clip_01": (41_200, "clip_01.mp4", 500)})
    with pytest.raises(ValueError, match="does not cover the matte"):
        rebase(project, {"clip_01": (41_000, "clip_01.mp4", 400)})
    result = rebase(project, {"clip_01": (40_800, "clip_01.mp4", 700)})
    assert result["assets"][1]["derivedFrom"]["offsetMs"] == 200
    assert result["layers"][0]["slot"]["source"]["inMs"] == 200


@pytest.mark.parametrize("name", ["../evil.mp4", "clip_01.mp4/../x", "notes.txt", "clip_1.exe"])
def test_bundles_with_unexpected_files_are_refused(tmp_path: Path, name: str) -> None:
    bundle = tmp_path / "b.zip"
    with zipfile.ZipFile(bundle, "w") as z:
        z.writestr("manifest.json", json.dumps({"pieces": []}))
        z.writestr(name, b"x")
    with pytest.raises(ValueError, match="unexpected file"):
        unpack(bundle, tmp_path / "out")
    assert not (tmp_path / "evil.mp4").exists()


def test_a_piece_that_is_not_a_video_is_refused(tmp_path: Path) -> None:
    bundle = tmp_path / "b.zip"
    manifest = {"pieces": [{"assetId": "clip_01", "startMs": 0, "file": "clip_01.mp4"}]}
    with zipfile.ZipFile(bundle, "w") as z:
        z.writestr("manifest.json", json.dumps(manifest))
        z.writestr("clip_01.mp4", b"not a video")
    with pytest.raises(MediaRejected):  # probed before anything decodes it
        unpack(bundle, tmp_path / "out")


@pytest.mark.parametrize(("width", "height"), [(1080, 1920), (1920, 1080), (1080, 1080)])
def test_delivery_watermark_stays_in_frame_above_the_edit(width: int, height: int) -> None:
    from copycut_media.render_job import with_watermark

    project = _project()
    project["meta"].update(width=width, height=height)
    project["layers"][0].update(id="copycut_export_brand_plate", zIndex=70)
    before = json.dumps(project)
    result = with_watermark(project)
    plate, mark = result["layers"][-2:]

    assert json.dumps(project) == before
    assert result["layers"][:-2] == project["layers"]
    assert len({layer["id"] for layer in result["layers"]}) == len(result["layers"])
    assert (plate["zIndex"], mark["zIndex"]) == (71, 72)
    assert (mark["startMs"], mark["endMs"]) == (0, project["meta"]["durationMs"])
    assert (mark["text"], mark["editable"]) == ("Made with CopyCut", False)
    box = plate["geometry"]["keyframes"][0]
    assert 0 <= box["x"] < box["x"] + box["w"] < 1
    assert 0 <= box["y"] < box["y"] + box["h"] < 1
    assert mark["position"]["x"] == box["x"] + box["w"] / 2


def test_rebase_drops_unselected_gallery_clips_without_altering_the_edit() -> None:
    project = _project()
    unused = {"id": "unused", "kind": "video", "durationMs": 5000, "uri": "unused.mp4"}
    project["assets"].append(unused)
    before = json.dumps(project)
    result = rebase(project, {"clip_01": (39_800, "clip_01.mp4", 5500)})

    assert [a["id"] for a in result["assets"]] == ["clip_01", "cut_alpha"]
    assert [layer["id"] for layer in result["layers"]] == [
        layer["id"] for layer in project["layers"]
    ]
    assert json.dumps(project) == before


def test_rebase_keeps_a_used_mattes_parent_and_the_soundtrack() -> None:
    project = _project()
    project["layers"] = project["layers"][2:]
    project["assets"].append({"id": "song", "kind": "audio", "uri": "song.m4a"})
    project["music"] = {"assetId": "song"}
    result = rebase(project, {"clip_01": (39_800, "clip_01.mp4", 5500)})

    assert [a["id"] for a in result["assets"]] == ["clip_01", "cut_alpha", "song"]
    assert result["assets"][1]["derivedFrom"]["offsetMs"] == 1200


@pytest.mark.parametrize("preview", [False, True])
def test_bundle_worker_selects_preview_without_changing_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, preview: bool
) -> None:
    from copycut_media import render_job
    from copycut_media.probe import ProbeResult

    project = _project()
    project["meta"].update(width=1920, height=1080)
    project["assets"][0].update(width=3840, height=2160)
    project["layers"].pop()  # profile-only match has no filled cut-out
    project_path = tmp_path / "p.json"
    project_path.write_text(json.dumps(project))
    bundle = tmp_path / "b.zip"
    with zipfile.ZipFile(bundle, "w") as z:
        z.writestr("manifest.json", json.dumps({"pieces": [
            {"assetId": "clip_01", "startMs": 39_800, "file": "clip_01.mp4"},
        ]}))  # fmt: skip
        z.writestr("clip_01.mp4", b"fixture")

    def probe(file: Path, _limits: Any) -> ProbeResult:
        assert file.read_bytes() == b"fixture"
        return ProbeResult(
            container="mov", kind="video", duration_ms=5500, width=960, height=540,
            fps=30, video_codec="h264", audio_codec=None, pix_fmt="yuv420p",
            color_transfer=None, hdr="none", size_bytes=7,
        )  # fmt: skip

    rendered: list[Path] = []

    def render(doc: dict[str, Any], media: Path, *_: Any, **kwargs: Any) -> None:
        rendered.append(media)
        assert doc["layers"][0]["slot"]["source"]["inMs"] == 200
        assert len(doc["assets"]) == 1
        assert doc["assets"][0]["width"] == (960 if preview else 3840)
        assert doc["assets"][0]["height"] == (540 if preview else 2160)
        assert kwargs == ({"preview": True} if preview else {})
        assert len(doc["layers"]) == (2 if preview else 4)
        if not preview:
            assert doc["layers"][-1]["text"] == "Made with CopyCut"

    monkeypatch.setattr(render_job, "probe", probe)
    monkeypatch.setattr(render_job, "render", render)
    monkeypatch.setattr("sys.argv", [
        "render_job", "--project", str(project_path), "--bundle", str(bundle),
        "--out", str(tmp_path / "o.mp4"), "--renderer", str(tmp_path),
        *(["--preview"] if preview else []),
    ])  # fmt: skip
    render_job.main()
    assert len(rendered) == 1 and not rendered[0].exists()
    assert json.loads(project_path.read_text()) == project


def _soundtrack(path: Path) -> None:
    with wave.open(str(path), "wb") as out:
        out.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        out.writeframes(bytes(8000 * 2 * 4))


def test_stage_trusted_soundtrack_preserves_offset_and_timing(tmp_path: Path) -> None:
    music = tmp_path / "approved.wav"
    _soundtrack(music)
    media = tmp_path / "pieces"
    media.mkdir()
    project = _project()
    project["music"] = {"assetId": None, "offsetMs": 1000, "beatsMs": [500]}
    layers_before = json.dumps(project["layers"])
    stage_soundtrack(project, music, media)

    assert project["music"] == {
        "assetId": "template_soundtrack",
        "offsetMs": 1000,
        "beatsMs": [500],
    }
    assert json.dumps(project["layers"]) == layers_before
    assert project["assets"][-1]["kind"] == "audio"
    assert (media / project["assets"][-1]["uri"]).read_bytes() == music.read_bytes()


def test_stage_refuses_track_that_ends_before_the_edit(tmp_path: Path) -> None:
    music = tmp_path / "approved.wav"
    _soundtrack(music)
    project = _project()
    project["music"] = {"offsetMs": 1001}
    with pytest.raises(ValueError, match="does not cover"):
        stage_soundtrack(project, music, tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["approved.wav"]


def test_uploaded_zip_cannot_supply_soundtrack(tmp_path: Path) -> None:
    bundle = tmp_path / "parts.zip"
    with zipfile.ZipFile(bundle, "w") as z:
        z.writestr("manifest.json", '{"pieces": []}')
        z.writestr("template_soundtrack.wav", "not from the catalog")
    media = tmp_path / "pieces"
    media.mkdir()
    with pytest.raises(ValueError, match="unexpected file"):
        unpack(bundle, media)
    assert list(media.iterdir()) == []
