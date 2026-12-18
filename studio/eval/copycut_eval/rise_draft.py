"""Compile one verified subject rise into a matched desktop draft, or keep the draft unchanged."""

from __future__ import annotations

import argparse
import copy
import json
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
from PIL import Image

from copycut_schema import validate_project

if TYPE_CHECKING:
    from .reference_rises import RiseReport


Json = dict[str, Any]
Masker = Callable[[Path, int, int], list[np.ndarray] | None]


@dataclass(frozen=True)
class Result:
    project: Json
    status: str
    masks: list[np.ndarray]
    uri: str | None = None


def ms(frame: int) -> int:
    return (frame * 1000 + 15) // 30


def frame(ms_value: int) -> int:
    """30 fps round-half-up rule used by the desktop renderer."""
    return (ms_value * 30 + 500) // 1000


def as_local(root: Path, uri: str) -> Path | None:
    candidate = Path(uri)
    if candidate.is_absolute() or ".." in candidate.parts or ":" in uri:
        return None
    full = root / candidate
    return full if full.resolve().is_relative_to(root.resolve()) and full.is_file() else None


def plain_full_frame(layer: Json, meta: Json) -> bool:
    g = layer.get("geometry", {})
    keys = g.get("keyframes", [])
    return (
        g.get("fit") == "cover"
        and len(keys) == 1
        and [keys[0].get(k) for k in ("tMs", "x", "y", "w", "h")] == [0, 0, 0, 1, 1]
        and 0 <= layer["startMs"] < layer["endMs"] <= meta["durationMs"]
        and not any(k in layer for k in ("mask", "clip", "transitionIn", "transitionOut", "cutout"))
    )


def sampling_size(width: int, height: int) -> tuple[int, int] | None:
    if width * 9 == height * 16:
        return 640, 360
    if width * 16 == height * 9:
        return 360, 640
    return None


def supported_source_rate(fps: float | None) -> bool:
    return fps == 30 or (fps is not None and abs(fps - 30000 / 1001) < 0.001)


def draft_events(report: RiseReport, *, localized: bool = False) -> list[Json]:
    if not localized:
        return [dict(lead) for lead in report["subjectLeads"]]
    leads = report["localizedLeads"]
    if len(leads) != 1:
        return []
    lead = leads[0]
    start, cut = lead["firstVisible"], lead["cut"]
    offsets = lead["shifts"]
    # Do not invent motion for gaps before the first tracked frame.
    if (
        start != lead["firstMatched"]
        or len(offsets) < 4
        or len(offsets) != cut - start
        or not all(0 < q < 48 for q in offsets)
        or any(a <= b for a, b in pairwise(offsets))
    ):
        return []
    return [
        {
            "start": start,
            "cut": cut,
            "settled": lead["settled"],
            "status": "moving_rise",
            # Diagnostic displacement is measured on the 64-row proxy.
            "localizedShifts": [q / 64 for q in offsets] + [0.0],
        }
    ]


def compile_draft(project: Json, events: list[Json], media: Path, masker: Masker) -> Result:
    """Return an untouched draft on any unsupported or unverified case. Never mutates input."""

    def fallback(reason: str) -> Result:
        return Result(project, reason, [])

    picks = [e for e in events if e.get("status") == "moving_rise"]
    if len(picks) != 1:
        return fallback("no_single_confident_rise")
    event = picks[0]
    start, cut, end = (event[k] for k in ("start", "cut", "settled"))
    meta = project["meta"]
    if meta["fps"] != 30 or not 0 < start < cut < end or not 4 <= end - start <= 16:
        return fallback("unsupported_timing")
    if ms(end) > meta["durationMs"]:
        return fallback("unsupported_timing")
    video = [row for row in project["layers"] if row["type"] == "video_region"]
    overlaps = [row for row in video if row["startMs"] < ms(end) and row["endMs"] > ms(start)]
    left = [row for row in overlaps if row["endMs"] == ms(cut) and row["startMs"] < ms(start)]
    right = [row for row in overlaps if row["startMs"] == ms(cut) and row["endMs"] >= ms(end)]
    if len(overlaps) != 2 or len(left) != 1 or len(right) != 1:
        return fallback("unmatched_or_layered_cut")
    if not all(plain_full_frame(row, meta) for row in (left[0], right[0])):
        return fallback("unsupported_geometry")

    incoming = right[0]
    source = incoming.get("slot", {}).get("source")
    if (
        not source
        or source.get("crop")
        or source.get("stabilize")
        or incoming.get("stabilization")
        or incoming.get("geometry", {}).get("sourceTurn")
        or incoming.get("timeMap")
    ):
        return fallback("no_uncropped_replacement")
    if incoming.get("tracks", {}).keys() - {"motionSmear", "smearAngle"}:
        return fallback("unsupported_tracks")
    plate = next((a for a in project["assets"] if a["id"] == source["assetId"]), None)
    if (
        not plate
        or not supported_source_rate(plate.get("fps"))
        or plate.get("alpha")
        or plate.get("hdr")
        not in (
            None,
            "none",
            "sdr",
        )
    ):
        return fallback("unsupported_asset")
    if (
        plate.get("width", 0) * meta["height"] != plate.get("height", 0) * meta["width"]
        or sampling_size(meta["width"], meta["height"]) is None
    ):
        return fallback("unsupported_crop")
    uri = plate.get("uri", "")
    path = as_local(media, uri) if uri else None
    if path is None:
        return fallback("missing_local_replacement")

    offset_frame = frame(source["inMs"]) - (cut - start)
    length = ms(end) - ms(start)
    offset = ms(offset_frame)
    if offset_frame < 0 or ms(offset_frame + end - start) > min(
        plate["durationMs"], source["outMs"]
    ):
        return fallback("short_replacement")

    tag = f"subject_rise_{start}"
    if any(row["id"] == tag for row in project["layers"]) or any(
        a["id"] == tag for a in project["assets"]
    ):
        return fallback("existing_subject_rise")
    if "localizedShifts" in event:
        shifts = event["localizedShifts"]
        max_shift = 0.75
    else:
        shifts = [row[4] for row in (event.get("fit") or {}).get("params", [])]
        max_shift = 0.55
    if len(shifts) != cut - start + 1 or any(not 0 <= q <= max_shift for q in shifts):
        return fallback("bad_motion_fit")

    masks = masker(path, offset_frame, end - start)
    if (
        masks is None
        or len(masks) != end - start
        or any(
            m.ndim != 2 or m.dtype != np.uint8 or m.shape != masks[0].shape or not np.any(m >= 128)
            for m in masks
        )
    ):
        return fallback("no_reliable_mask")

    h, w = masks[0].shape
    if w * plate["height"] != h * plate["width"]:
        return fallback("misaligned_mask")

    draft = copy.deepcopy(project)
    draft["assets"].append(
        {
            "id": tag,
            "kind": "video",
            "uri": tag,
            "width": w,
            "height": h,
            "fps": 30,
            "durationMs": length,
            "alpha": True,
            "derivedFrom": {"assetId": plate["id"], "offsetMs": offset},
            "matteFrames": {"count": end - start, "fps": 30},
        }
    )
    layer = {
        "id": tag,
        "type": "video_region",
        "startMs": ms(start),
        "endMs": ms(end),
        "zIndex": max(left[0]["zIndex"], incoming["zIndex"]) + 1,
        "geometry": copy.deepcopy(incoming["geometry"]),
        "slot": {
            "slotId": tag,
            "signature": {"minContinuousMs": length},
            "source": {"assetId": tag, "inMs": 0, "outMs": length},
        },
        "tracks": {
            "y": [
                {
                    "tMs": ms(f) - ms(start),
                    "v": float(shifts[min(f - start, cut - start)]),
                    "ease": "hold",
                }
                for f in range(start, end)
            ]
        },
    }
    if incoming.get("effects"):
        layer["effects"] = copy.deepcopy(incoming["effects"])
    draft["layers"].append(layer)
    validate_project(draft)
    # Fade out the overlay after the underlying full-frame replacement takes over.
    out = [
        np.rint(m * (1 - (i - (cut - start) + 1) / (end - cut + 1))).astype(np.uint8)
        if i >= cut - start
        else m
        for i, m in enumerate(masks)
    ]
    return Result(draft, "applied", out, tag)


def link_media(source: Path, target: Path) -> None:
    target.parent.mkdir(exist_ok=True, parents=True)
    if target.exists():
        return
    try:
        target.hardlink_to(source)
    except OSError:
        shutil.copyfile(source, target)


def main() -> None:
    from .reference_rises import inspect
    from .rise_render_frames import make_frame_reader
    from .rise_subject import make_masker

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--project", required=True, type=Path, help="matched project JSON or props.json")
    p.add_argument("--reference", required=True, type=Path)
    p.add_argument(
        "--media", required=True, type=Path, help="existing local public media directory"
    )
    p.add_argument(
        "--out", required=True, type=Path, help="new directory for draft and draft media"
    )
    p.add_argument("--models", type=Path, default=Path("~/.cache/copycut/models").expanduser())
    p.add_argument("--browser-executable", type=Path, help="local Chrome or Chromium")
    p.add_argument(
        "--localized-rise", action="store_true", help="opt in to the experimental localized rise"
    )
    args = p.parse_args()
    payload = json.loads(args.project.read_text())
    project = payload.get("project", payload)
    validate_project(project)
    args.out.mkdir()
    report = inspect(args.reference)
    size = sampling_size(project["meta"]["width"], project["meta"]["height"]) or (640, 360)
    reader = make_frame_reader(args.out, args.browser_executable, size)
    diagnostics: Json = {"riseMode": "localized"} if args.localized_rise else {}
    r = compile_draft(
        project,
        draft_events(report, localized=args.localized_rise),
        args.media,
        make_masker(args.models, reader, size, diagnostics),
    )
    args.out.joinpath("project.json").write_text(json.dumps(r.project, indent=2))
    args.out.joinpath("props.json").write_text(json.dumps({"project": r.project}, indent=2))
    args.out.joinpath("subject-rise.json").write_text(
        json.dumps({"status": r.status, **diagnostics}, indent=2)
    )
    dst = args.out / "public"
    dst.mkdir()
    for asset in project["assets"]:
        uri = asset.get("uri", "")
        root = args.media / uri
        if uri and root.is_dir() and root.resolve().is_relative_to(args.media.resolve()):
            for child in root.glob("*.png"):
                if child.resolve().is_relative_to(args.media.resolve()):
                    link_media(child, dst / uri / child.name)
        else:
            source = as_local(args.media, uri)
            if source is not None:
                link_media(source, dst / uri)
    if r.uri:
        folder = dst / r.uri
        folder.mkdir(exist_ok=False, parents=True)
        for i, matte in enumerate(r.masks):
            Image.fromarray(matte).save(folder / f"{i:06d}.png")
    print(r.status)


if __name__ == "__main__":
    main()
