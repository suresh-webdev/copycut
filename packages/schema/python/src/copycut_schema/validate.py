"""Project validation: JSON Schema (structure) + semantic rules (cross-field invariants).

The JSON Schema cannot express cross-field rules, so they live here. Every service that
accepts a project (API, assistant, analyzer, footage matcher) MUST go through
`validate_project` — never trust a project dict that has not passed it.

Hard invariant (CLAUDE.md §2.3, continuity rule): each video slot maps to exactly ONE source
asset and ONE continuous interval. The schema guarantees the shape ({assetId, inMs, outMs});
this module checks the interval itself.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from functools import cache
from importlib import resources
from itertools import pairwise
from typing import Any

from jsonschema import Draft202012Validator

from .models import Project
from .presets import check_blocks

# One frame of slack when comparing source length to slot length (rounding of ms timestamps).
_FRAME_TOLERANCE = 1

# color_correct params {gains: [r, g, b], scale, offset, gamma}: out = clamp(in*gain*scale +
# offset) ** gamma per channel. Safety bounds only (the footage grader stays far inside them):
# anything outside is a broken or hostile document, not a correction.
# color_grade auto looks (footage grader, engine/footage/look.py): explicit per-channel tone
# tables + saturation + skin protection, so the renderer needs no look definitions of its own.
AUTO_LOOKS = frozenset({"golden_warm", "lush_vivid", "muted_film", "clean_airy", "night"})
_LOOK_KEYS = {"look", "strength", "curves", "saturation", "skinProtect"}
_CORRECT_BOUNDS = {
    "gain": (0.5, 2.0),
    "scale": (0.5, 2.0),
    "offset": (-0.5, 0.5),
    "gamma": (0.5, 2.0),
}


@dataclass(frozen=True, slots=True)
class Issue:
    code: str
    path: str
    message: str


class ProjectValidationError(ValueError):
    def __init__(self, issues: list[Issue]) -> None:
        self.issues = issues
        summary = "; ".join(f"{i.code} at {i.path}: {i.message}" for i in issues[:5])
        more = f" (+{len(issues) - 5} more)" if len(issues) > 5 else ""
        super().__init__(f"{len(issues)} validation issue(s): {summary}{more}")


@cache
def load_schema() -> dict[str, Any]:
    text = resources.files("copycut_schema").joinpath("project.schema.json").read_text("utf-8")
    schema: dict[str, Any] = json.loads(text)
    return schema


@cache
def _validator() -> Draft202012Validator:
    return Draft202012Validator(load_schema())


def check_structure(doc: Any) -> list[Issue]:
    issues = []
    for err in sorted(_validator().iter_errors(doc), key=lambda e: list(e.absolute_path)):
        path = "/" + "/".join(str(p) for p in err.absolute_path)
        issues.append(Issue("SCHEMA", path, err.message))
    return issues


def check_semantics(doc: dict[str, Any]) -> list[Issue]:
    """Cross-field rules. Assumes `doc` already passed `check_structure`."""
    issues: list[Issue] = []
    meta = doc["meta"]
    duration = meta["durationMs"]
    frame_ms = 1000.0 / float(meta["fps"])
    tolerance_ms = frame_ms * _FRAME_TOLERANCE

    assets = {a["id"]: a for a in doc.get("assets", [])}
    if len(assets) != len(doc.get("assets", [])):
        issues.append(Issue("DUPLICATE_ID", "/assets", "asset ids must be unique"))

    music = doc.get("music")
    beats: list[int] = (music or {}).get("beatsMs", [])
    if beats != sorted(beats):
        issues.append(Issue("BEATS_ORDER", "/music/beatsMs", "beats must be sorted ascending"))
    if music and music.get("assetId") is not None:
        a = assets.get(music["assetId"])
        if a is None:
            issues.append(Issue("UNKNOWN_ASSET", "/music/assetId", "music asset not in assets"))
        elif a["kind"] != "audio":
            issues.append(Issue("ASSET_KIND", "/music/assetId", "music asset must be audio"))
        elif music.get("offsetMs", 0) >= a.get("durationMs", math.inf):
            issues.append(
                Issue("MUSIC_OFFSET", "/music/offsetMs", "offset is past the music's end")
            )

    for a_id, a in assets.items():
        if a["kind"] in ("video", "audio") and "durationMs" not in a:
            issues.append(
                Issue("ASSET_DURATION", f"/assets/{a_id}", "video/audio needs durationMs")
            )

    seen_layers: set[str] = set()
    seen_slots: set[str] = set()
    layer_ids = {la["id"] for la in doc["layers"]}
    for idx, layer in enumerate(doc["layers"]):
        lp = f"/layers/{idx}"
        if layer["id"] in seen_layers:
            issues.append(Issue("DUPLICATE_ID", f"{lp}/id", f"duplicate layer id {layer['id']}"))
        seen_layers.add(layer["id"])

        start, end = layer["startMs"], layer["endMs"]
        if not start < end:
            issues.append(Issue("LAYER_TIME", lp, "startMs must be < endMs"))
        if end > duration:
            issues.append(Issue("LAYER_TIME", lp, "endMs exceeds meta.durationMs"))
        for key in ("startBeat", "endBeat"):
            if key in layer and layer[key] >= len(beats):
                issues.append(Issue("BEAT_INDEX", f"{lp}/{key}", "beat index out of range"))

        if layer["type"] == "video_region":
            issues.extend(_check_region(doc, layer, lp, assets, seen_slots, tolerance_ms))
        issues.extend(Issue(*i) for i in check_blocks(doc, layer, lp, layer_ids))

    issues.extend(_check_cutouts(doc, assets, tolerance_ms))
    return issues


def _parent_time(asset: dict[str, Any], t_ms: int) -> tuple[str, int]:
    """(root asset id, time on it) for time `t_ms` of `asset`, following one derivedFrom hop."""
    parent = asset.get("derivedFrom")
    if parent is None:
        return asset["id"], t_ms
    return parent["assetId"], t_ms + parent.get("offsetMs", 0)


def _matte_frames_fault(asset: dict[str, Any], assets: dict[str, dict[str, Any]]) -> str | None:
    """Why a matte-frames asset (ADR 0009) cannot be drawn, or None.

    The frames hold alpha only, so the colour must come from a real clip (never another
    matte), and the frames must cover the asset's own length.
    """
    frames = asset["matteFrames"]
    if not asset.get("alpha", False) or asset["kind"] != "video":
        return "matte frames need a video asset with alpha: true"
    parent = assets.get(asset.get("derivedFrom", {}).get("assetId", ""))
    if parent is None:
        return "matte frames need derivedFrom: the clip the colour comes from"
    if parent["kind"] != "video" or parent.get("alpha", False):
        return "the colour of matte frames must come from an original video"
    frame_ms = 1000 / frames["fps"]
    if abs(frames["count"] * frame_ms - asset.get("durationMs", 0)) > frame_ms:
        return "count / fps must equal the asset's durationMs within one frame"
    return None


def _check_cutouts(
    doc: dict[str, Any], assets: dict[str, dict[str, Any]], tolerance_ms: float
) -> list[Issue]:
    """Cut-out layers: alpha source, valid link, and continuity with the slot they belong to."""
    issues: list[Issue] = []
    for a_id, a in assets.items():
        parent = a.get("derivedFrom")
        if parent is not None and (parent["assetId"] not in assets or parent["assetId"] == a_id):
            issues.append(Issue("UNKNOWN_ASSET", f"/assets/{a_id}/derivedFrom", "unknown parent"))
        if "matteFrames" in a and (reason := _matte_frames_fault(a, assets)):
            issues.append(Issue("MATTE_FRAMES", f"/assets/{a_id}/matteFrames", reason))

    regions = [(i, la) for i, la in enumerate(doc["layers"]) if la["type"] == "video_region"]
    by_slot = {la["slot"]["slotId"]: la for _, la in regions}
    for idx, layer in regions:
        # One level only: every shot of a group names the group's first shot.
        first = by_slot.get(layer["slot"].get("sameClipAs", ""))
        if "sameClipAs" in layer["slot"] and (
            first is None or first is layer or "cutout" in first or "cutout" in layer
            or "sameClipAs" in first["slot"]
        ):  # fmt: skip
            issues.append(
                Issue("SAME_CLIP_LINK", f"/layers/{idx}/slot/sameClipAs", "unknown or invalid slot")
            )
        cutout = layer.get("cutout")
        if cutout is None:
            continue
        lp = f"/layers/{idx}"
        src = layer["slot"]["source"]
        asset = assets.get(src["assetId"]) if src else None
        if asset is not None and not asset.get("alpha", False):
            issues.append(
                Issue("CUTOUT_ALPHA", f"{lp}/slot/source", "cut-out needs an alpha asset")
            )

        target_id = cutout.get("continues")
        if target_id is None:
            continue
        target = by_slot.get(target_id)
        if target is None or target is layer or "cutout" in target:
            issues.append(Issue("CUTOUT_LINK", f"{lp}/cutout/continues", "unknown or invalid slot"))
            continue
        # A matte can hold the first frame of its linked interval. Its source offset
        # is checked below just like a moving matte.
        child_has_retime = any(key["v"] != 0 for key in layer.get("timeMap", []))
        if child_has_retime or "timeMap" in target:
            issues.append(
                Issue(
                    "CUTOUT_LINK",
                    f"{lp}/cutout/continues",
                    "linked source must be linear and its matte linear or held at the first frame",
                )
            )
        t_src = target["slot"]["source"]
        t_asset = assets.get(t_src["assetId"]) if t_src else None
        if asset is None or t_asset is None or src is None or t_src is None:
            continue  # template, or not filled yet
        # Same original footage, same source-to-timeline offset: the subject is the same moment
        # of the same video the linked slot shows, so nothing is stitched from another clip.
        own_root, own_t = _parent_time(asset, src["inMs"])
        tgt_root, tgt_t = _parent_time(t_asset, t_src["inMs"])
        own_offset = own_t - layer["startMs"]
        tgt_offset = tgt_t - target["startMs"]
        if own_root != tgt_root or abs(own_offset - tgt_offset) > tolerance_ms:
            issues.append(
                Issue(
                    "CUTOUT_CONTINUITY",
                    f"{lp}/slot/source",
                    f"cut-out must come from the same footage and moment as slot {target_id}",
                )
            )
    return issues


def _in(value: Any, bound: str) -> bool:
    lo, hi = _CORRECT_BOUNDS[bound]
    return isinstance(value, (int, float)) and not isinstance(value, bool) and lo <= value <= hi


def _num(v: Any, lo: float, hi: float) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi


def _auto_look_ok(p: dict[str, Any]) -> bool:
    curves = p.get("curves")
    return (
        set(p) == _LOOK_KEYS
        and _num(p["strength"], 0, 1)
        and _num(p["saturation"], 0.5, 1.5)
        and _num(p["skinProtect"], 0, 1)
        and isinstance(curves, dict)
        and set(curves) == {"r", "g", "b"}
        and all(
            isinstance(t, list) and 2 <= len(t) <= 64 and all(_num(v, 0, 1) for v in t)
            for t in curves.values()
        )
    )


def _check_color_correct(effects: list[dict[str, Any]], ep: str) -> list[Issue]:
    """At most one color_correct, FIRST (it is the starting point every later effect builds
    on, e.g. the creative look), with every param present and inside the safety bounds. An
    auto look (`color_grade` with a look from AUTO_LOOKS) must carry well-formed numbers."""
    issues: list[Issue] = []
    for i, e in enumerate(effects):
        params = e.get("params") or {}
        if e["type"] == "color_grade" and params.get("look") in AUTO_LOOKS:
            if not _auto_look_ok(params):
                issues.append(
                    Issue(
                        "COLOR_GRADE",
                        f"{ep}/{i}/params",
                        "auto look needs strength, curves r/g/b (2-64 values 0-1), "
                        "saturation 0.5-1.5 and skinProtect 0-1, nothing else",
                    )
                )
            continue
        if e["type"] != "color_correct":
            continue
        if i != 0:
            issues.append(
                Issue("COLOR_CORRECT", f"{ep}/{i}", "color_correct must be the first effect")
            )
        p = e.get("params") or {}
        gains = p.get("gains")
        ok = (
            isinstance(gains, list)
            and len(gains) == 3
            and all(_in(g, "gain") for g in gains)
            and all(_in(p.get(k), k) for k in ("scale", "offset", "gamma"))
            and set(p) == {"gains", "scale", "offset", "gamma"}
        )
        if not ok:
            issues.append(
                Issue(
                    "COLOR_CORRECT",
                    f"{ep}/{i}/params",
                    "needs gains[3], scale, offset, gamma in range",
                )
            )
    return issues


def _check_region(
    doc: dict[str, Any],
    layer: dict[str, Any],
    lp: str,
    assets: dict[str, dict[str, Any]],
    seen_slots: set[str],
    tolerance_ms: float,
) -> list[Issue]:
    issues: list[Issue] = []
    layer_len = layer["endMs"] - layer["startMs"]

    # geometry and the optional mask follow the same keyframe rules
    tracks = [("geometry", layer["geometry"]["keyframes"])]
    if "mask" in layer:
        tracks.append(("mask", layer["mask"]["keyframes"]))
    for name, keyframes in tracks:
        times = [k["tMs"] for k in keyframes]
        if any(b <= a for a, b in pairwise(times)):
            issues.append(Issue("KEYFRAME_ORDER", f"{lp}/{name}", "keyframe tMs must increase"))
        if times and times[-1] > layer_len:
            issues.append(Issue("KEYFRAME_ORDER", f"{lp}/{name}", "keyframe beyond layer end"))

    issues.extend(_check_color_correct(layer.get("effects", []), f"{lp}/effects"))
    if time_map := layer.get("timeMap"):
        tp = f"{lp}/timeMap"
        times = [k["tMs"] for k in time_map]
        if times[0] != 0 or times[-1] > layer_len or any(b <= a for a, b in pairwise(times)):
            issues.append(
                Issue("TRACK_ORDER", tp, "keys must begin at zero and advance within the layer")
            )
        values = [k["v"] for k in time_map]
        if not all(0 <= v <= 1 for v in values) or any(b < a for a, b in pairwise(values)):
            issues.append(
                Issue(
                    "TRACK_RANGE", tp, "source progress must stay within 0 and 1 and never decrease"
                )
            )

    slot = layer["slot"]
    if slot["slotId"] in seen_slots:
        issues.append(
            Issue("DUPLICATE_ID", f"{lp}/slot/slotId", f"duplicate slot {slot['slotId']}")
        )
    seen_slots.add(slot["slotId"])

    src = slot["source"]
    sp = f"{lp}/slot/source"
    if src is None:
        return issues
    if doc["kind"] == "template":
        issues.append(Issue("TEMPLATE_HAS_SOURCE", sp, "templates must have empty slots"))

    # --- continuity rule ---
    in_ms, out_ms = src["inMs"], src["outMs"]
    if not in_ms < out_ms:
        issues.append(Issue("CONTINUITY", sp, "outMs must be > inMs"))
        return issues
    src_len = out_ms - in_ms
    if abs(src_len - layer_len) > tolerance_ms:
        issues.append(
            Issue(
                "CONTINUITY",
                sp,
                f"source interval {src_len}ms must equal slot length {layer_len}ms "
                "(one continuous interval)",
            )
        )
    min_len = slot.get("signature", {}).get("minContinuousMs")
    if min_len is not None and src_len + tolerance_ms < min_len:
        issues.append(Issue("CONTINUITY", sp, f"interval shorter than minContinuousMs {min_len}"))

    asset = assets.get(src["assetId"])
    if asset is None:
        issues.append(Issue("UNKNOWN_ASSET", f"{sp}/assetId", "asset not in project assets"))
        return issues
    if asset["kind"] not in ("video", "image"):
        issues.append(Issue("ASSET_KIND", f"{sp}/assetId", "slot source must be video or image"))
    if time_map and asset["kind"] != "video":
        issues.append(Issue("ASSET_KIND", f"{sp}/assetId", "source time map needs video"))
    if asset["kind"] == "video" and "durationMs" in asset and out_ms > asset["durationMs"]:
        issues.append(Issue("CONTINUITY", sp, "interval extends past end of asset"))
    if track := src.get("stabilize"):
        times = [k["tMs"] for k in track["keyframes"]]
        if (
            times[0] != 0
            or times[-1] > min(layer_len, src_len)
            or any(b <= a for a, b in pairwise(times))
        ):
            issues.append(Issue("KEYFRAME_ORDER", f"{sp}/stabilize", "invalid stabilization times"))
        if (
            asset["kind"] != "video"
            or not asset.get("width")
            or not asset.get("height")
            or layer["geometry"].get("fit", "cover") != "cover"
        ):
            issues.append(Issue("STABILIZATION", sp, "stabilization needs sized cover-fit video"))
    return issues


def check_project(doc: Any) -> list[Issue]:
    issues = check_structure(doc)
    if issues:
        return issues
    return check_semantics(doc)


def validate_project(doc: Any) -> Project:
    """Validate a project/template dict and return the typed model. Raises on any issue."""
    issues = check_project(doc)
    if issues:
        raise ProjectValidationError(issues)
    return Project.model_validate(doc)
