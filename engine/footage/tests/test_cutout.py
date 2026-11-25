"""Cut-outs from the user's footage (ADR 0004 item 5): planned from the slot's clip and the
stored descriptions; the alpha video carries the clip's own pixels with the matte."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any, cast

import pytest
import torch

from copycut_footage.assign import Candidate, SlotSpec, assign
from copycut_footage.candidates import Shot, Window
from copycut_footage.config import MatchConfig
from copycut_footage.cutout import (
    fill_cutouts,
    plan,
    read_frames,
    sam_size,
    write_alpha,
)
from copycut_footage.cutout_context import (
    mask_score,
    person_mask_fit,
    subject_height,
    tag_settings,
)
from copycut_footage.describe import Box, Description
from copycut_footage.scoring import WindowStats

REPO = Path(__file__).resolve().parents[3]
CFG = MatchConfig.load()
LAB = CFG.labels
PERSON = Box("person", 0.3, 0.2, 0.7, 0.95)


@pytest.fixture
def project() -> dict[str, Any]:
    doc: dict[str, Any] = json.loads((REPO / "templates/himachal_v1.json").read_text())
    doc["kind"] = "project"
    doc["assets"] = [{"id": "clip_01", "kind": "video", "durationMs": 60_000, "width": 1080,
                      "height": 1920, "uri": "clip_01.mp4"}]  # fmt: skip
    hero = next(la for la in doc["layers"] if la["id"] == "hero")
    hero["slot"]["source"] = {"assetId": "clip_01", "inMs": 10_000,
                              "outMs": 10_000 + hero["endMs"] - hero["startMs"]}  # fmt: skip
    return doc


def test_a_cut_out_is_the_same_moment_of_its_slots_clip(project: dict[str, Any]) -> None:
    hero = next(la for la in project["layers"] if la["id"] == "hero")
    cut = next(la for la in project["layers"] if la["id"] == "hero_cut")
    descs = {"clip_01": [Description(t, "", [PERSON]) for t in range(10_000, 12_000, 500)]}
    jobs, unmade = plan(project, descs, LAB)
    job = next(j for j in jobs if j.layer_id == "hero_cut")
    offset = 10_000 - hero["startMs"]
    assert (job.in_ms, job.out_ms) == (cut["startMs"] + offset, cut["endMs"] + offset)
    assert job.asset_id == "clip_01" and job.box == PERSON
    assert job.in_ms <= job.prompt_ms < job.out_ms
    assert unmade["fg_cut"] == "unlinked"  # not tied to any shot of the template


def test_no_subject_of_the_kind_means_no_cut_out(project: dict[str, Any]) -> None:
    tiny = Box("person", 0.5, 0.5, 0.52, 0.55)  # too small to cut out
    boat = Box("boat", 0.1, 0.1, 0.9, 0.9)
    descs = {"clip_01": [Description(t, "", [tiny, boat]) for t in range(10_000, 12_000, 500)]}
    jobs, unmade = plan(project, descs, LAB)
    assert not jobs and {"hero_cut", "hero_flash"} <= set(unmade)


@pytest.mark.parametrize(
    ("subject", "label"), [("food", "steamed dumplings"), ("vehicle", "river boat")]
)
def test_generic_foreground_respects_its_anchors_object_class(
    project: dict[str, Any], subject: str, label: str
) -> None:
    hero = next(la for la in project["layers"] if la["id"] == "hero")
    cut = next(la for la in project["layers"] if la["id"] == "hero_cut")
    hero["slot"]["signature"]["subject"] = subject
    cut["cutout"]["subject"] = "foreground"
    building = Box("train station building", 0.03, 0.04, 0.96, 0.95)
    subject_box = Box(label, 0.3, 0.35, 0.6, 0.65)
    candidates = [
        Description(t, "A boat near a building", [building]) for t in range(10000, 12000, 500)
    ]
    assert plan(project, {"clip_01": candidates}, LAB)[1]["hero_cut"] == "no_subject"
    for sample in candidates:
        sample.boxes.append(subject_box)
    jobs, _ = plan(project, {"clip_01": candidates}, LAB)
    assert next(job for job in jobs if job.layer_id == "hero_cut").box == subject_box


def test_sam_size_keeps_the_aspect() -> None:
    assert sam_size(1080, 1920, 1024) == (576, 1024)
    assert sam_size(3840, 2160, 1024) == (1024, 576)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_alpha_video_keeps_the_clips_pixels_inside_the_matte(tmp_path: Path) -> None:
    clip = tmp_path / "c.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=0x30a050:s=320x180:d=2:r=30",
         "-pix_fmt", "yuv420p", str(clip)],
        check=True, timeout=60,
    )  # fmt: skip
    frames = read_frames(clip, 500, 1000, 30.0, 160, 90)
    assert len(frames) == 15 and frames[0].shape == (90, 160, 3)
    mask = torch.zeros(90, 160, dtype=torch.bool)
    mask[:, 80:] = True  # right half is the "subject"
    out = tmp_path / "a.webm"
    write_alpha(clip, 500, 1000, [mask] * len(frames), 30.0, out)
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-c:v", "libvpx-vp9", "-i", str(out), "-frames:v", "1",
         "-f", "rawvideo", "-pix_fmt", "rgba", "-"],
        capture_output=True, check=True, timeout=60,
    ).stdout  # fmt: skip
    px = torch.frombuffer(bytearray(raw), dtype=torch.uint8).view(180, 320, 4)
    assert px[90, 40, 3] < 20 and px[90, 280, 3] > 235  # transparent left, opaque right
    assert abs(int(px[90, 280, 1]) - 0xA0) < 12  # the clip's own green, full resolution


RULES = MatchConfig.load().matte


@pytest.mark.parametrize(
    ("foreground", "background", "mode", "rejected"),
    [
        ("Men standing on top of a building.", "A small town with mountains.", "natural", True),
        ("People standing on a street.", "A view from the top of a skyscraper.", "natural", True),
        ("People walking down a path.", "A view of a bridge over a river.", "natural", True),
        ("People hiking along a trail.", "A view of a valley.", "natural", False),
        ("People on top of a building.", "A view from an observation deck.", "natural", False),
        ("People standing together.", "A view of a bridge over a river.", "natural", False),
        ("People on top of a building.", "A view of the mountains.", "silhouette", False),
        ("People on top of a building.", "A view of the mountains.", "same_source", False),
        ("People on top of a building.", "A view of the mountains.", "partial_plate", False),
        ("People on top of a building.", "A view of the mountains.", "stale_caption", False),
        ("People on top of a building.", "A view of the mountains.", "hidden_plate", True),
    ],
)
def test_realistic_cutout_checks_the_plate_it_appears_over(
    foreground: str,
    background: str,
    mode: str,
    rejected: bool,
) -> None:
    def layer(layer_id: str, start: int, end: int, z: int) -> dict[str, Any]:
        return {
            "id": layer_id, "type": "video_region", "startMs": start, "endMs": end, "zIndex": z,
            "geometry": {"keyframes": [{"tMs": 0, "x": 0, "y": 0, "w": 1, "h": 1}]},
            "slot": {"slotId": layer_id, "source": {
                "assetId": layer_id, "inMs": 1000 + start, "outMs": 1000 + end,
            }},
        }  # fmt: skip

    plate = layer("plate", 0, 1000, 0)
    plate["clip"] = {"shape": "ellipse"}
    plate["tracks"] = {
        "clipProgress": [
            {"tMs": 0, "v": 0},
            {"tMs": 300, "v": 0.5 if mode == "partial_plate" else 1},
        ],
    }
    anchor = layer("anchor", 650 if mode == "same_source" else 1000, 2000, 1)
    child = layer("child", 650, 1000, 2)
    child["cutout"] = {"subject": "person", "continues": "anchor"}
    if mode == "silhouette":
        child["tracks"] = {
            "brightness": [{"tMs": 0, "v": 0}],
            "invert": [{"tMs": 0, "v": 1}],
        }
    project = {
        "layers": [plate, anchor, child],
        "assets": [{"id": aid, "durationMs": 6000} for aid in ("plate", "anchor")],
    }
    desc = {
        "anchor": [Description(1800, foreground, [PERSON])],
        "plate": [Description(4000 if mode == "stale_caption" else 1800, background, [])],
    }
    if mode == "hidden_plate":
        hidden = layer("hidden", 0, 1000, 1)
        hidden["tracks"] = {"opacity": [{"tMs": 0, "v": 0}]}
        project["layers"].append(hidden)
        project["assets"].append({"id": "hidden", "durationMs": 6000})
        desc["hidden"] = [Description(1800, "A view from an observation deck.", [])]
    jobs, unmade = plan(project, desc, LAB)
    assert (not jobs, unmade.get("child")) == (
        (True, "context_mismatch") if rejected else (False, None)
    )


def test_a_person_is_not_cut_out_over_a_shot_that_already_has_one(
    project: dict[str, Any],
) -> None:
    """A pre-roll cut-out of a snorkeller over another snorkel shot read as one person twice."""
    pre = next(la for la in project["layers"] if la.get("cutout", {}).get("subject") == "people")
    slot = next(la for la in project["layers"]
                if la.get("slot", {}).get("slotId") == pre["cutout"]["continues"])  # fmt: skip
    under = next(la for la in project["layers"] if la["type"] == "video_region"
                 and "cutout" not in la and la["startMs"] < pre["endMs"]
                 and pre["startMs"] < la["endMs"] and la is not slot)  # fmt: skip
    under["slot"]["signature"]["subject"] = "scenery"  # the reference showed nobody there
    project["assets"].append({"id": "clip_02", "kind": "video", "durationMs": 60_000,
                              "width": 1080, "height": 1920, "uri": "clip_02.mp4"})  # fmt: skip
    slot["slot"]["source"] = {"assetId": "clip_01", "inMs": 10_000,
                              "outMs": 10_000 + slot["endMs"] - slot["startMs"]}  # fmt: skip
    under["slot"]["source"] = {"assetId": "clip_02", "inMs": 0,
                               "outMs": under["endMs"] - under["startMs"]}  # fmt: skip
    group = [PERSON, Box("person", 0.05, 0.2, 0.25, 0.95)]
    descs = {"clip_01": [Description(t, "", group) for t in range(0, 60_000, 500)]}
    descs["clip_02"] = [Description(t, "", [Box("boat", 0.1, 0.4, 0.9, 0.9)])
                        for t in range(0, 60_000, 500)]  # fmt: skip
    _, unmade = plan(project, descs, LAB)
    assert pre["id"] not in unmade  # nobody else on screen: it can be made
    descs["clip_02"] = [Description(t, "", [PERSON]) for t in range(0, 60_000, 500)]
    _, unmade = plan(project, descs, LAB)
    assert unmade[pre["id"]] == "doubled"

    under["tracks"] = {"opacity": [{"tMs": 0, "v": 0}]}
    jobs, unmade = plan(project, descs, LAB)
    assert any(job.layer_id == pre["id"] for job in jobs)
    assert pre["id"] not in unmade

    under["tracks"]["opacity"].append({"tMs": 1, "v": 1})
    _, unmade = plan(project, descs, LAB)
    assert unmade[pre["id"]] == "doubled"

    # over a shot the reference itself filled with people, the pairing is the edit (v26's
    # hikers cut out over the hikers): kept
    under["slot"]["signature"]["subject"] = "people"
    _, unmade = plan(project, descs, LAB)
    assert pre["id"] not in unmade


def test_a_plate_under_a_person_cut_out_is_kept_clean_only_while_they_meet() -> None:
    """The matcher asks for no person exactly where the planner would drop the cut-out."""
    plate = {
        "id": "plate",
        "type": "video_region",
        "startMs": 1000,
        "endMs": 4000,
        "geometry": {"keyframes": [{"tMs": 0, "x": 0, "y": 0, "w": 1, "h": 1}]},
        "slot": {"slotId": "plate", "signature": {"subject": "vehicle"}, "source": None},
    }
    lead = {"id": "lead", "type": "video_region", "startMs": 3000, "endMs": 5000,
            "cutout": {"subject": "person", "continues": "next"}}  # fmt: skip
    clean, handles, leads = person_mask_fit(plate, [lead])
    assert (clean, handles, leads) == ([(2000, 3000)], [], [])
    window, shot = Window("clip", 10_000, 13_000), Shot("clip", 0, 20_000)
    nobody = Description(12_500, "", [])  # while the cut-out shows
    early = [Description(10_500, "", [PERSON]), nobody]  # a person, but before it shows
    late = [Description(10_500, "", []), Description(12_500, "", [PERSON])]
    assert mask_score(window, early, [shot], (clean, [], []), {}, LAB, 0.65) == 1
    assert mask_score(window, late, [shot], (clean, [], []), {}, LAB, 0.65) < 1
    plate["slot"]["signature"]["subject"] = "people"  # people in the reference too: no need
    assert person_mask_fit(plate, [lead]) == ([], [], [])


def hero_len(project: dict[str, Any]) -> int:
    hero = next(la for la in project["layers"] if la["id"] == "hero")
    return int(hero["endMs"] - hero["startMs"])


def test_cut_outs_not_made_leave_the_project_and_say_why(project: dict[str, Any]) -> None:
    from copycut_footage.fill import drop_unmade_cutouts, refused_at_the_cut

    cutout = next(la for la in project["layers"] if la.get("cutout") and la["id"] not in {
        "hero_cut", "fg_cut"
    })  # fmt: skip
    cutout["slot"]["source"] = {"assetId": "alpha", "inMs": 0, "outMs": 100}
    project["warnings"].extend(
        {"code": "FOOTAGE_MISSING", "layerId": layer_id, "message": "x"}
        for layer_id in ("hero_cut", cutout["id"])
    )
    refused = refused_at_the_cut(project, {"hero_cut": "bad_matte", "fg_cut": "no_slot"})
    assert refused == {"shot_01": ("clip_01", 10_000, 10_000 + hero_len(project))}
    n = drop_unmade_cutouts(project, {"hero_cut": "bad_matte", "fg_cut": "no_slot"})
    ids = {la["id"] for la in project["layers"]}
    assert n == 2 and "hero_cut" not in ids and "fg_cut" not in ids and "hero" in ids
    notes = [w for w in project["warnings"] if w["code"] == "EDIT_ADAPTED"]
    assert {w["layerId"] for w in notes} == {"hero", "fg_cut"}
    assert any("separated cleanly" in w["message"] for w in notes)
    assert not any(w["code"] == "FOOTAGE_MISSING" for w in project["warnings"])


@pytest.mark.parametrize("subject", [PERSON, Box("basket", 0.3, 0.2, 0.7, 0.8), None])
def test_brief_negative_uses_incoming_subject_or_clean_cut(subject: Box | None) -> None:
    from copycut_footage.cutout import adapt_negative_flashes

    def layer(name: str, start: int) -> dict[str, Any]:
        return {
            "id": name,
            "type": "video_region",
            "startMs": start,
            "endMs": start + 1000,
            "geometry": {"keyframes": [{"tMs": 0, "x": 0, "y": 0, "w": 1, "h": 1}]},
            "slot": {"slotId": name, "source": {"assetId": name, "inMs": 2000, "outMs": 3000}},
        }

    incoming = layer("second", 1000)
    incoming["presets"] = [{"name": "negative", "fromMs": 0, "toMs": 167}]
    incoming["tracks"] = {"invert": [{"tMs": 0, "v": 1}]}
    project = {
        "meta": {"fps": 30},
        "layers": [layer("first", 0), incoming],
        "assets": [{"id": name, "durationMs": 6000} for name in ("first", "second")],
    }
    if subject is not None:
        incoming["presets"].append({"name": "zoom_blur_in", "fromMs": 0, "toMs": 167})
    desc = {"second": [Description(1950, "", [subject])]} if subject is not None else {}
    assert adapt_negative_flashes(project, desc, LAB, 400) == int(subject is not None)
    assert "presets" not in incoming and "tracks" not in incoming
    jobs, unmade = plan(project, desc, LAB)
    assert not unmade
    if subject is not None:
        assert len(jobs) == 1 and jobs[0].box == subject
        assert (jobs[0].in_ms, jobs[0].out_ms) == (1833, 2000)
    else:
        assert not jobs
    assert adapt_negative_flashes(project, desc, LAB, 400) == 0


def test_matte_handle_must_keep_the_person_within_the_same_shot() -> None:
    window = Window("clip", 1000, 2000)
    person = Description(2100, "", [PERSON])
    empty = Description(2100, "", [])
    cropped = Description(2100, "", [Box("person", 0, 0.2, 0.7, 0.95)])
    shot = Shot("clip", 0, 3000)
    bounds = [(1000, 1500)]
    assert mask_score(window, [person], [shot], ([], bounds, []), {}, LAB, 0.65) == 1
    assert mask_score(window, [empty], [shot], ([], bounds, []), {}, LAB, 0.65) < 1
    assert mask_score(window, [cropped], [shot], ([], bounds, []), {}, LAB, 0.65) < 1
    cut_shots = [Shot("clip", 0, 2000), Shot("clip", 2000, 3000)]
    assert mask_score(window, [person], cut_shots, ([], bounds, []), {}, LAB, 0.65) < 1


def test_a_slot_is_scored_on_its_cut_outs_subject_at_that_cut_outs_moment() -> None:
    """The matcher asks what the planner will: v24's grill lead had its pot only earlier in the
    window, and a generic matte over a food shot needs food, not just any foreground."""
    grill = {
        "id": "grill",
        "type": "video_region",
        "startMs": 0,
        "endMs": 3000,
        "slot": {"slotId": "grill", "signature": {"subject": "food"}, "source": None},
    }
    lead = {"id": "lead", "type": "video_region", "startMs": 2000, "endMs": 3000,
            "cutout": {"subject": "foreground", "continues": "grill"}}  # fmt: skip
    needs = person_mask_fit(grill, [lead])
    assert needs == ([], [], [(lead, None)])
    window, shot = Window("clip", 10_000, 13_000), Shot("clip", 0, 20_000)
    bread = Box("bread", 0.2, 0.3, 0.8, 0.9)
    late = [Description(10_500, "", []), Description(12_500, "", [bread])]
    early = [Description(10_500, "", [bread]), Description(12_500, "", [])]
    wrong_kind = [Description(10_500, "", []), Description(12_500, "", [PERSON])]
    for descs, ok in ((late, True), (early, False), (wrong_kind, False)):
        score = mask_score(window, descs, [shot], needs, grill, LAB, 0.65)
        assert (score == 1) is ok


def test_on_screen_height_follows_the_crop_and_cover_fit() -> None:
    cut = {"geometry": {"keyframes": [{"tMs": 0, "x": 0, "y": 0, "w": 1, "h": 1}]}}
    height = subject_height(cut, 16 / 9, 16 / 9, None)
    assert height(Box("person", 0.2, 0.25, 0.4, 0.75)) == pytest.approx(0.5)
    zoomed = subject_height(cut, 16 / 9, 16 / 9, {"x": 0.0, "y": 0.0, "w": 0.5, "h": 0.5})
    assert zoomed(Box("person", 0.1, 0.0, 0.2, 0.25)) == pytest.approx(0.5)  # 2x on screen
    band = {"geometry": {"keyframes": [{"tMs": 0, "x": 0, "y": 0.3, "w": 1, "h": 0.4}]}}
    assert subject_height(band, 16 / 9, 16 / 9, None)(Box("p", 0, 0, 1, 1)) == pytest.approx(0.4)


def test_a_subject_much_smaller_than_the_references_is_not_cut_out(
    project: dict[str, Any],
) -> None:
    """v26: a distant figure inside the panel window made the effect invisible."""
    far = Box("person", 0.1, 0.48, 0.9, 0.56)  # separable area, but short on screen
    descs = {"clip_01": [Description(t, "", [far]) for t in range(10_000, 12_000, 500)]}
    _, unmade = plan(project, descs, LAB)
    assert unmade["hero_cut"] == "small_subject"
    for la in project["layers"]:
        la.get("cutout", {}).pop("subjectBox", None)  # no measured reference: no size rule
    jobs, _ = plan(project, descs, LAB)
    assert any(job.layer_id == "hero_cut" for job in jobs)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_the_subject_is_chosen_on_the_frame_the_cut_out_shows(
    project: dict[str, Any], tmp_path: Path
) -> None:
    """v26: a box from a description 1.7 s away prompted SAM onto a bush. The shown frame is
    described again; a figure too small there is refused before SAM runs."""
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=0x30a050:s=108x192:d=13:r=30",
         "-pix_fmt", "yuv420p", str(tmp_path / "clip_01.mp4")],
        check=True, timeout=60,
    )  # fmt: skip
    project["assets"][0]["uri"] = "clip_01.mp4"
    for la in project["layers"]:  # keep hero_cut only, so one job runs
        if la.get("cutout") and la["id"] != "hero_cut":
            la["cutout"].pop("continues", None)
    stale = {"clip_01": [Description(t, "", [PERSON]) for t in range(10_000, 12_000, 500)]}

    class FakeSam:
        def __init__(self) -> None:
            self.prompts: list[Box] = []

        def track(self, frames: list[torch.Tensor], at: int, box: Box) -> list[torch.Tensor]:
            self.prompts.append(box)
            return [torch.zeros(frames[0].shape[:2], dtype=torch.bool)] * len(frames)

    sam = FakeSam()
    far = Box("person", 0.1, 0.48, 0.9, 0.56)
    _, unmade = fill_cutouts(project, tmp_path, stale, LAB, cast(Any, sam), 192, RULES,
                             lambda t, rgb: Description(t, "", [far]))  # fmt: skip
    assert unmade["hero_cut"] == "small_subject" and not sam.prompts
    near = Box("person", 0.35, 0.3, 0.65, 0.9)
    fill_cutouts(project, tmp_path, stale, LAB, cast(Any, sam), 192, RULES,
                 lambda t, rgb: Description(t, "", [near]))  # fmt: skip
    assert sam.prompts == [near]  # the fresh box, not the stored one


def test_the_search_avoids_a_plate_whose_setting_clashes_with_the_cut_out() -> None:
    """A rooftop traveler cut out over a street plate is dropped by the planner, so the global
    search should rather take a slightly weaker plate that suits them."""
    full = {"keyframes": [{"tMs": 0, "x": 0, "y": 0, "w": 1, "h": 1}]}

    def region(slot: str, start: int, end: int, **extra: Any) -> dict[str, Any]:
        return {"id": slot, "type": "video_region", "startMs": start, "endMs": end,
                "geometry": full, "slot": {"slotId": slot, "signature": {}, "source": None},
                **extra}  # fmt: skip

    template = {"layers": [
        region("plate", 0, 2000), region("hero", 2000, 4000),
        region("lead", 1500, 2000, zIndex=5,
               cutout={"subject": "person", "continues": "hero"}),
    ]}  # fmt: skip
    stats = WindowStats(motion_spread=0.0, **{f: 0.5 for f in WindowStats.__dataclass_fields__
                                              if f != "motion_spread"})  # fmt: skip
    rooftop = Candidate(Window("roof", 0, 2000), 0.8, stats)
    street = Candidate(Window("street", 0, 2000), 0.9, stats)
    river = Candidate(Window("river", 0, 2000), 0.85, stats)
    seen = {
        "roof": [Description(t, "a man standing on the top of a building", []) for t in (0, 2000)],
        "street": [Description(t, "people walking down the street", []) for t in (0, 2000)],
        "river": [Description(t, "a view of a river in a city", []) for t in (0, 2000)],
    }
    slots = [SlotSpec("plate", 2000, 0), SlotSpec("hero", 2000, 2000)]
    candidates = {"plate": [street, river], "hero": [rooftop]}
    assert assign(slots, candidates, CFG)["plate"] == street  # blind: the better score wins
    slots, candidates = tag_settings(template, slots, candidates, seen)
    assert slots[1].clashes == (("plate", "lead"),)
    picked = assign(slots, candidates, CFG)
    assert picked["plate"] is not None and picked["plate"].window.asset_id == "river"


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_a_failed_matte_tries_the_next_subject_box(project: dict[str, Any], tmp_path: Path) -> None:
    """v26's ridge: the largest box was a broken full-width one, the next a clean person."""
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=0x30a050:s=108x192:d=13:r=30",
         "-pix_fmt", "yuv420p", str(tmp_path / "clip_01.mp4")],
        check=True, timeout=60,
    )  # fmt: skip
    project["assets"][0]["uri"] = "clip_01.mp4"
    for la in project["layers"]:
        if la.get("cutout") and la["id"] != "hero_cut":
            la["cutout"].pop("continues", None)
    broken, person = Box("person", 0.05, 0.25, 0.95, 0.95), Box("man", 0.35, 0.3, 0.65, 0.9)

    class FakeSam:
        def __init__(self) -> None:
            self.prompts: list[Box] = []

        def track(self, frames: list[torch.Tensor], at: int, box: Box) -> list[torch.Tensor]:
            self.prompts.append(box)
            h, w = frames[0].shape[:2]
            m = torch.zeros(h, w, dtype=torch.bool)
            if box is person:  # a clean matte of the person; nothing for the broken box
                m[int(0.35 * h) : int(0.85 * h), int(0.4 * w) : int(0.6 * w)] = True
            return [m] * len(frames)

    sam = FakeSam()
    stored = {"clip_01": [Description(t, "", [PERSON]) for t in range(10_000, 12_000, 500)]}
    made, unmade = fill_cutouts(project, tmp_path, stored, LAB, cast(Any, sam), 192, RULES,
                                lambda t, rgb: Description(t, "", [broken, person]))  # fmt: skip
    assert sam.prompts == [broken, person]
    assert made == 1 and "hero_cut" not in unmade


def test_the_note_gives_the_most_telling_reason_of_all_attempts() -> None:
    from copycut_footage.fill import telling_reason

    assert telling_reason({"small_subject", "off_title"}, "small_subject") == "off_title"
    assert telling_reason({"no_subject"}, "no_subject") == "no_subject"
    assert telling_reason(set(), "unlinked") == "unlinked"
