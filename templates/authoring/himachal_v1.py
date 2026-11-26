"""Authoring source for templates/himachal_v1.json (the Himachal answer key).

Every number below was measured frame by frame on the reference Reel
(templates/videos/template.mp4 — local only, never committed: 720x1280, 30 fps, 654 frames).
The JSON is the product artefact; this file records HOW it was measured so the key can be
corrected instead of re-derived. After editing, regenerate and validate:

    .venv/bin/python templates/authoring/himachal_v1.py && make test

Measurement method (frame numbers are 0-based reference frames):
- Band box: rows/columns where most pixels are non-black, per frame.
- Cuts: mean absolute frame difference inside the band (and inside each strip for the intro).
- Mask vs scale: feature-tracked zoom inside montage clips is 0.000/frame while the band grows,
  so the footage is NOT rescaled — the band is a clip window over a fixed 4:3 footage box.
- Text: ink boxes of thresholded glyphs on the black title section (frames 119-176).
- Camera motion: sparse optical flow + RANSAC similarity fit per slot (px/frame at 720 wide).
- Beats: librosa beat tracker on the extracted audio, stored as detected (the track is not a
  single regular grid: the phase shifts at the title and at the features section). Visual events
  lead the detected beats by roughly 1-4 frames, so `startBeat` snaps with an asymmetric window.

Cut-outs: four moments layer a matted subject over another clip. Each is a `cutout` layer
(person over the strips, foreground held over two skies, hikers and flowers arriving before
their own shot). Their frame ranges are measured; the mattes come from a segmentation step.

Known limits (also declared in the template's `warnings`):
- The font is matched by eye only (looks like Gill Sans); FONT_APPROXIMATED.
- shotType/subject/colorMood are human labels; the first 11 montage clips are visible only as a
  sliver under 60 px tall, so their labels are low confidence.
"""

from __future__ import annotations

import json
from itertools import pairwise
from pathlib import Path
from typing import Any

from subject_boxes import apply as apply_subject_boxes

from copycut_schema.presets import expand_presets

OUT = Path(__file__).resolve().parents[1] / "himachal_v1.json"

FPS = 30
REF_W, REF_H = 720, 1280  # reference pixel grid the measurements were taken on
TOTAL_FRAMES = 654

# The footage box: full-width 4:3 band, vertically centred (rows 370-910 of 1280).
BAND_TOP, BAND_BOTTOM = 370, 910

# --- Intro (frames 0-106): hero shot, six strips pop in left to right, band collapses ---------
HERO = (0, 32)  # fully covered once the sixth strip lands
STRIP_EDGES_PX = [0, 112, 235, 360, 482, 600, 720]
STRIP_START = [5, 10, 16, 21, 26, 32]
INTRO_END = 107
# Band collapse, three stepped linear moves: (frame, top row, bottom row).
COLLAPSE = [
    (71, 370, 910),
    (77, 420, 860),
    (86, 420, 860),
    (93, 532, 748),
    (100, 532, 748),
    (106, 644, 676),
]

# --- Title (frames 119-401): hard in, hard out; main word decodes from random characters -----
TEXT_START, TEXT_END = 119, 402
SCRAMBLE_END = 161  # first frame showing the final word

# --- Montage (frames 177-404): band re-opens linearly while clips cut every ~4 frames --------
MONTAGE_CUTS = [
    177, 180, 184, 188, 192, 195, 199, 203, 207, 211, 215, 219, 223, 227, 231, 235, 239, 243,
    247, 251, 254, 258, 262, 266, 270, 274, 278, 282, 286, 290, 294, 298, 302, 306, 310, 314,
    318, 322, 326, 330, 334, 338, 342, 346, 350, 354, 358, 361, 365, 369, 373, 377, 381, 385,
    389, 393, 397, 401, 405,
]  # fmt: skip
OPEN_START = (177, 639)  # (frame, top row): 2 px tall
OPEN_END = (404, 370)  # fully open

# --- Features (frames 405-653): full band, hard cuts ----------------------------------------
FEATURE_CUTS = [405, 431, 462, 490, 504, 535, 550, 564, 580, 600, 608, 654]

STATIC = {"type": "static", "speed": "slow"}
Tags = tuple[str, str, str, dict[str, str], str]  # shotType, subject, colorMood, motion, notes

# (shotType, subject, colorMood, motion, notes) — human labels + measured motion.
INTRO_TAGS: list[Tags] = [
    ("wide", "person", "cool", STATIC, "Hero: person standing in front of a snow peak."),
    ("wide", "scenery", "warm", STATIC, "Strip 1: sunlit snow peak."),
    ("wide", "animal", "neutral", STATIC, "Strip 2: horse grazing below a hilltop shrine."),
    ("wide", "scenery", "warm", STATIC, "Strip 3: golden clouds over a ridge."),
    ("wide", "scenery", "cool", STATIC, "Strip 4: blue sky over a green meadow."),
    ("wide", "scenery", "dark", STATIC, "Strip 5: dusk clouds over a dark ridge."),
    ("wide", "scenery", "warm", STATIC, "Strip 6: village houses under a mountain."),
]

SLIVER = "Visible only as a thin sliver; label is low confidence."
MONTAGE_TAGS: list[Tags] = [
    ("wide", "scenery", "dark", STATIC, SLIVER),
    ("wide", "scenery", "warm", STATIC, SLIVER),
    ("wide", "scenery", "muted", STATIC, SLIVER),
    ("wide", "scenery", "warm", STATIC, SLIVER),
    ("wide", "scenery", "bright", STATIC, SLIVER),
    ("wide", "scenery", "dark", STATIC, SLIVER),
    ("wide", "scenery", "dark", STATIC, SLIVER),
    ("close", "person", "warm", STATIC, SLIVER),
    ("medium", "other", "warm", STATIC, SLIVER),
    ("wide", "scenery", "warm", STATIC, SLIVER),
    ("wide", "scenery", "muted", STATIC, SLIVER),
    ("wide", "scenery", "neutral", STATIC, "Rocky riverbed."),
    ("wide", "person", "cool", STATIC, "Person silhouetted against a pale sky."),
    ("wide", "scenery", "cool", STATIC, "Mountain range."),
    ("wide", "scenery", "dark", STATIC, "Forested hillside."),
    ("wide", "scenery", "saturated", STATIC, "Autumn trees along a road."),
    ("wide", "scenery", "warm", STATIC, "Low sun flare."),
    ("wide", "scenery", "warm", STATIC, "Hazy warm ridges."),
    ("wide", "scenery", "dark", STATIC, "Sunset through trees."),
    ("wide", "scenery", "muted", STATIC, "Mountain behind foliage."),
    ("wide", "scenery", "cool", STATIC, "Snow mountain, person low in frame."),
    ("medium", "person", "warm", STATIC, "Man in a cap from behind."),
    ("medium", "person", "cool", STATIC, "Hiker with a backpack in mist."),
    ("wide", "scenery", "bright", STATIC, "Hazy layered ridges."),
    ("wide", "scenery", "warm", STATIC, "Prayer flags against the sky."),
    ("medium", "object", "muted", STATIC, "Prayer flags over a rooftop."),
    ("medium", "person", "muted", STATIC, "Person from behind facing mountains."),
    ("wide", "scenery", "warm", STATIC, "Peaks in warm haze."),
    ("close", "person", "cool", STATIC, "Selfie-style man with sunglasses."),
    ("close", "vehicle", "saturated", STATIC, "Motorbike rider on a forest road."),
    ("wide", "vehicle", "saturated", STATIC, "Road through forest from the bike."),
    ("wide", "scenery", "dark", STATIC, "Red horizon at dusk."),
    ("extreme_wide", "people", "bright", STATIC, "Two people on boulders under a big sky."),
    ("medium", "vehicle", "neutral", STATIC, "Person with a motorcycle, mountains behind."),
    ("wide", "scenery", "cool", STATIC, "Snowy range."),
    ("medium", "person", "cool", STATIC, "Person sitting on a rock facing mountains."),
    ("wide", "scenery", "dark", {"type": "tilt", "dir": "down", "speed": "slow"},
     "Sunset through tree silhouettes."),
    ("medium", "person", "bright", STATIC, "Man with a walking stick from behind, mist."),
    ("wide", "animal", "saturated", STATIC, "Sheep on a forest slope."),
    ("wide", "scenery", "warm", STATIC, "Hill village at golden hour."),
    ("wide", "other", "saturated", STATIC, "Prayer flags over a garden cafe."),
    ("wide", "scenery", "cool", STATIC, "Snow range above a meadow house."),
    ("wide", "scenery", "warm", STATIC, "Village houses under mountains."),
    ("wide", "scenery", "warm", STATIC, "Snow peak with grass in the foreground."),
    ("wide", "animal", "neutral", STATIC, "Horse grazing beside tents."),
    ("wide", "scenery", "dark", STATIC, "Golden clouds over a dark ridge."),
    ("medium", "person", "cool", STATIC, "Hiker with a backpack facing a snow mountain."),
    ("medium", "person", "bright", STATIC, "Person silhouetted against misty mountains."),
    ("wide", "scenery", "neutral", STATIC, "Rocks and tall forest trees."),
    ("wide", "scenery", "cool", {"type": "handheld", "speed": "slow"},
     "Snow peak under a dark sky."),
    ("wide", "animal", "cool", STATIC, "Horses grazing below peaks."),
    ("wide", "animal", "cool", STATIC, "Sheep in blue-green mist."),
    ("wide", "scenery", "bright", {"type": "orbit", "speed": "medium"},
     "Looking straight up at a blossoming tree, camera rotating."),
    ("wide", "person", "neutral", STATIC, "Person walking across river boulders."),
    ("extreme_wide", "people", "warm", STATIC, "Paragliders over a landing field at dusk."),
    ("medium", "people", "warm", STATIC, "Monks walking past a prayer wheel."),
    ("wide", "scenery", "warm", STATIC, "Hillside at golden hour."),
    ("wide", "other", "bright", {"type": "handheld", "speed": "slow"}, "Monastery gate."),
]  # fmt: skip

FEATURE_TAGS: list[Tags] = [
    ("extreme_wide", "scenery", "bright", STATIC, "Boulders on a meadow under a big cloudy sky."),
    ("wide", "scenery", "warm", STATIC, "Stormy orange sunset sky."),
    ("wide", "scenery", "dark", STATIC, "Dark ridge with a red horizon at dusk."),
    ("medium", "people", "neutral", {"type": "pan", "dir": "right", "speed": "medium"},
     "Two hikers walking uphill in profile; camera tracks them."),
    ("extreme_wide", "scenery", "cool", STATIC, "Cloud bank over a snow range."),
    ("wide", "scenery", "saturated", STATIC, "Valley huts below snow peaks."),
    ("wide", "animal", "saturated", STATIC, "Sheep grazing on a green slope."),
    ("wide", "scenery", "dark", STATIC, "Storm light breaking over a peak."),
    ("wide", "scenery", "muted", {"type": "tilt", "dir": "up", "speed": "slow"},
     "Forested hill under a cream sky."),
    ("close", "object", "warm", {"type": "handheld", "speed": "medium"},
     "Hand holding a bunch of small flowers."),
    ("extreme_wide", "scenery", "cool", STATIC, "Meadow and trees with a distant snow range."),
]  # fmt: skip

# Beat tracker output (reference frames); median interval 14.63 frames = 123.05 BPM.
BPM = 123.05
DETECTED_BEATS = [
    13.24, 29.26, 43.89, 59.21, 74.54, 89.16, 103.79, 123.30, 137.23, 152.56, 165.09, 179.72,
    195.05, 209.68, 224.30, 238.93, 254.26, 268.89, 283.52, 298.14, 312.77, 327.40, 342.73,
    357.36, 371.98, 386.61, 401.94, 419.35, 433.98, 448.61, 463.24, 478.56, 493.89, 507.82,
    523.15, 537.77, 552.40, 567.03, 581.66, 596.29, 611.61, 625.55,
]  # fmt: skip
# A layer gets startBeat when a beat falls in [start - 60 ms, start + 150 ms] (cuts lead beats).
BEAT_SNAP_BEFORE_MS, BEAT_SNAP_AFTER_MS = 60, 150

# --- Cut-outs: a matted subject drawn above other layers ------------------------------------
# (layer id, start, end, zIndex, subject, layer whose footage it continues or None, tags)
HERO_FLASH = 37  # the hero cut-out turns into a white silhouette here and fades out by 46
CUTOUTS: list[tuple[str, int, int, int, str, str | None, Tags]] = [
    ("hero_cut", 5, HERO_FLASH, 2, "person", "hero",
     ("wide", "person", "cool", STATIC,
      "The hero's person stays in front of the strips as they pop in.")),
    ("hero_flash", HERO_FLASH, 46, 2, "person", "hero",
     ("wide", "person", "bright", STATIC,
      "Same person as a white silhouette, fading out.")),
    ("fg_cut", 417, 449, 1, "foreground", None,
     ("extreme_wide", "people", "neutral", STATIC,
      "Meadow, boulders and two standing people, held as a foreground over two skies.")),
    ("feat_04_pre", 475, 490, 1, "people", "feat_04",
     ("medium", "people", "neutral", {"type": "pan", "dir": "right", "speed": "medium"},
      "The hikers and their grass foreground arrive 15 frames before their own shot.")),
    ("feat_10_pre", 593, 600, 1, "object", None,
     ("close", "object", "saturated", STATIC,
      "The flower bunch floats in the centre for 7 frames before the hand shot.")),
]  # fmt: skip

WARNINGS: list[dict[str, str]] = [
    {
        "code": "LOW_CONFIDENCE",
        "layerId": "feat_10_pre",
        "message": "The flower bunch grows and turns while it floats (frames 593-599). Its "
        "path and scale are not measured; the cut-out is placed as it sits in its footage.",
    },
    {
        "code": "FONT_APPROXIMATED",
        "layerId": "title_main",
        "message": "Font identified by eye as Gill Sans, a licensed font; every render draws "
        "it with the bundled open stand-in Cabin, and size and tracking are fitted to the "
        "reference ink with Cabin. Letter shapes still differ slightly.",
    },
    {
        "code": "LOW_CONFIDENCE",
        "message": "Slot labels (shotType/subject/colorMood) are human labels. Montage slots "
        "mont_01 to mont_11 are visible only as a sliver under 60 px tall. refFrames are "
        "placeholders until embeddings are computed from the reference.",
    },
]


def ms(frame: int) -> int:
    """Reference frame → ms, round half up (same rule as renderer/exporter timecode)."""
    return (2 * frame * 1000 + FPS) // (2 * FPS)


def rel_x(px: float) -> float:
    return round(px / REF_W, 4)


def rel_y(px: float) -> float:
    return round(px / REF_H, 4)


def rect(x0: float, x1: float, top: float, bottom: float) -> dict[str, float]:
    return {"x": rel_x(x0), "y": rel_y(top), "w": rel_x(x1 - x0), "h": rel_y(bottom - top)}


def beats_ms() -> list[int]:
    return [round(f * 1000 / FPS) for f in DETECTED_BEATS]


def nearest_beat(t_ms: int, beats: list[int]) -> int | None:
    idx = min(range(len(beats)), key=lambda i: abs(beats[i] - t_ms))
    lead = beats[idx] - t_ms
    return idx if -BEAT_SNAP_BEFORE_MS <= lead <= BEAT_SNAP_AFTER_MS else None


def open_top(frame: int) -> float:
    """Top row of the re-opening band at `frame` (linear, symmetric about the centre)."""
    (f0, y0), (f1, y1) = OPEN_START, OPEN_END
    return max(float(y1), y0 + (frame - f0) * (y1 - y0) / (f1 - f0))


def region(
    layer_id: str,
    slot_no: int,
    start: int,
    end: int,
    box: dict[str, float],
    tags: Tags,
    beats: list[int],
    z: int = 0,
    mask: list[dict[str, Any]] | None = None,
    snap_beat: bool = True,
    cutout: dict[str, str] | None = None,
) -> dict[str, Any]:
    shot_type, subject, mood, motion, notes = tags
    slot_id = f"shot_{slot_no:02d}"
    layer: dict[str, Any] = {
        "id": layer_id,
        "type": "video_region",
        "startMs": ms(start),
        "endMs": ms(end),
        "zIndex": z,
        "geometry": {"keyframes": [{"tMs": 0, **box, "ease": "hold"}], "fit": "cover"},
        "slot": {
            "slotId": slot_id,
            "signature": {
                "refFrames": [f"emb:ref/{slot_id}_{p}" for p in ("start", "mid", "end")],
                "shotType": shot_type,
                "subject": subject,
                "motion": dict(motion),
                "minContinuousMs": ms(end) - ms(start),
                "colorMood": mood,
                "pose": None,
                "notes": notes,
            },
            "source": None,
        },
        "effects": [],
    }
    beat = nearest_beat(ms(start), beats) if snap_beat else None
    if beat is not None:
        layer["startBeat"] = beat
    if mask is not None:
        layer["mask"] = {"keyframes": mask}
    if cutout is not None:
        layer["cutout"] = cutout
    return layer


def strip_mask(start: int, x0: int, x1: int) -> list[dict[str, Any]]:
    """Strip's clip window: full height until the collapse, then the three stepped moves."""
    points = [(start, BAND_TOP, BAND_BOTTOM), *COLLAPSE]
    return [
        {"tMs": ms(f) - ms(start), **rect(x0, x1, top, bottom), "ease": "linear"}
        for f, top, bottom in points
    ]


def montage_mask(start: int, end: int) -> list[dict[str, Any]]:
    out = []
    for f in (start, end):
        top = open_top(f)
        out.append({"tMs": ms(f) - ms(start), **rect(0, REF_W, top, REF_H - top), "ease": "linear"})
    return out


def text_layer(
    layer_id: str,
    text: str,
    centre_px: tuple[float, float],
    size_rel: float,
    weight: int,
    spacing: float,
    anim_in: str,
    anim_ms: int,
) -> dict[str, Any]:
    return {
        "id": layer_id,
        "type": "text",
        "startMs": ms(TEXT_START),
        "endMs": ms(TEXT_END),
        "zIndex": 10,
        "text": text,
        "editable": True,
        "position": {"x": rel_x(centre_px[0]), "y": rel_y(centre_px[1])},
        "style": {
            "fontFamily": "Gill Sans",
            "weight": weight,
            "sizeRel": size_rel,
            "color": "#FFFFFF",
            "letterSpacing": spacing,
            "align": "center",
        },
        "animation": {"in": anim_in, "out": "none", "durationMs": anim_ms},
    }


def build() -> dict[str, Any]:
    beats = beats_ms()
    band = rect(0, REF_W, BAND_TOP, BAND_BOTTOM)
    layers: list[dict[str, Any]] = []
    slot_no = 1

    layers.append(region("hero", slot_no, *HERO, band, INTRO_TAGS[0], beats))
    slot_no += 1
    for i, start in enumerate(STRIP_START):
        x0, x1 = STRIP_EDGES_PX[i], STRIP_EDGES_PX[i + 1]
        box = rect(x0, x1, BAND_TOP, BAND_BOTTOM)
        layers.append(
            region(
                f"strip_{i + 1}", slot_no, start, INTRO_END, box, INTRO_TAGS[i + 1], beats,
                z=1, mask=strip_mask(start, x0, x1),
            )
        )  # fmt: skip
        slot_no += 1

    montage = list(pairwise(MONTAGE_CUTS))
    if len(montage) != len(MONTAGE_TAGS):
        raise ValueError(f"{len(montage)} montage clips but {len(MONTAGE_TAGS)} tag rows")
    for i, (start, end) in enumerate(montage):
        layers.append(
            region(
                f"mont_{i + 1:02d}", slot_no, start, end, band, MONTAGE_TAGS[i], beats,
                mask=montage_mask(start, end), snap_beat=False,  # cuts are ~16th notes
            )
        )  # fmt: skip
        slot_no += 1

    features = list(pairwise(FEATURE_CUTS))
    if len(features) != len(FEATURE_TAGS):
        raise ValueError(f"{len(features)} feature clips but {len(FEATURE_TAGS)} tag rows")
    for i, (start, end) in enumerate(features):
        tags = FEATURE_TAGS[i]
        layers.append(region(f"feat_{i + 1:02d}", slot_no, start, end, band, tags, beats))
        slot_no += 1

    slot_of = {la["id"]: la["slot"]["slotId"] for la in layers}
    for layer_id, start, end, z, subject, continues, tags in CUTOUTS:
        cut = {"subject": subject}
        if continues is not None:
            cut["continues"] = slot_of[continues]
        layer = region(
            layer_id, slot_no, start, end, band, tags, beats, z=z, snap_beat=False, cutout=cut
        )
        if layer_id == "hero_flash":
            layer["presets"] = [  # ADR 0003: a preset, expanded into tracks below
                {"name": "silhouette_white", "fromMs": 0, "toMs": ms(end) - ms(start)}
            ]
            fade = [
                {"tMs": 0, **band, "opacity": 1, "ease": "linear"},
                {"tMs": ms(end) - ms(start), **band, "opacity": 0, "ease": "linear"},
            ]
            layer["geometry"]["keyframes"] = fade
        layers.append(layer)
        slot_no += 1

    # Text. Positions are ink-box centres; cap heights 46 px and 13 px at 1280 tall.
    scramble_ms = ms(SCRAMBLE_END) - ms(TEXT_START)
    layers += [
        # Refitted 2026-11-26 to the bundled Gill Sans stand-in (Cabin): reference ink boxes on
        # frames 250-350 (title x 108-592, y 644-689; tags 110-180, 310-409, 543-591, y 613-624).
        text_layer(
            "title_main", "HIMACHAL", (347.6, 666.1), 0.05, 400, 0.43, "scramble", scramble_ms
        ),
        text_layer("tag_left", "MOVING", (145.5, 619.1), 0.014, 400, 0.075, "none", 0),
        text_layer("tag_centre", "POSTCARDS", (359.7, 619.1), 0.014, 400, 0.034, "none", 0),
        text_layer("tag_right", "FROM", (567, 619.1), 0.014, 400, 0.073, "none", 0),
    ]

    return {
        "schemaVersion": "1.1",
        "id": "himachal_v1",
        "kind": "template",
        "meta": {
            "title": "Himachal — moving postcards",
            "durationMs": ms(TOTAL_FRAMES),
            "fps": FPS,
            "width": 1080,
            "height": 1920,
            "styleFamily": "black-bg-strips",
        },
        "assets": [],
        "music": {
            "assetId": None,
            "bpm": BPM,
            "beatsMs": beats,
            "sections": [
                {"name": "intro_strips", "startMs": 0},
                {"name": "title", "startMs": ms(INTRO_END)},
                {"name": "montage", "startMs": ms(MONTAGE_CUTS[0])},
                {"name": "features", "startMs": ms(FEATURE_CUTS[0])},
            ],
        },
        "background": {"type": "solid", "color": "#000000"},
        "layers": layers,
        "provenance": {
            "createdBy": "hand",
            "confidence": {"cuts": 0.97, "layout": 0.95, "text": 0.85, "music": 0.8, "labels": 0.6},
        },
        "warnings": WARNINGS,
    }


if __name__ == "__main__":
    doc = build()
    apply_subject_boxes(doc, "himachal_v1")
    expand_presets(doc)  # presets → tracks (copycut_schema, ADR 0003)
    OUT.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {OUT}")
