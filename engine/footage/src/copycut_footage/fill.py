"""Turn an assignment into a project (CLAUDE.md §5.2 steps 7-8).

Per slot (ADR 0004): good match → use · weaker fit → use and say so · no suitable window → leave
the slot empty and ask for footage with the shot type and duration the template needs.
"""

from __future__ import annotations

import copy
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

from copycut_schema import refresh_upscale_warnings

from .assign import Candidate
from .candidates import Shot
from .config import MatchConfig
from .content import Vectors

_SHOT = {
    "extreme_wide": "a very wide",
    "wide": "a wide",
    "medium": "a medium",
    "close": "a close-up",
    "extreme_close": "an extreme close-up",
    "detail": "a detail",
}
_MOTION = {"static": "from a steady camera", "handheld": "handheld"}
MAX_MESSAGE = 500  # schema limit for a warning message


@dataclass(frozen=True, slots=True)
class FootageAsset:
    """One user video, as probed. `uri` is where the renderer will find it."""

    id: str
    duration_ms: int
    width: int
    height: int
    fps: float
    uri: str
    hdr: str = "none"  # carried so preview/export know to tone-map HLG/PQ footage
    capture_order: int | None = (
        None  # relative order in the user's selection; never in project JSON
    )


@dataclass(frozen=True, slots=True)
class MatchSummary:
    good: int
    usable: int
    missing: int
    cutouts_waiting: int
    adapted: int = 0  # edits adapted to the footage (EDIT_ADAPTED)
    cutouts_made: int = 0  # cut-outs segmented from the user's footage (cutout.py)


def describe_needed(layer: dict[str, Any]) -> str:
    """Plain-language description of the footage a slot wants."""
    sig = layer["slot"].get("signature", {})
    seconds = (layer["endMs"] - layer["startMs"]) / 1000
    shot = _SHOT.get(sig.get("shotType", ""), "a")
    subject = {"other": "", "scenery": "scenery"}.get(
        sig.get("subject", ""), sig.get("subject", "")
    )
    motion = (sig.get("motion") or {}).get("type")
    how = _MOTION.get(motion or "", f"with a {motion}" if motion else "")
    parts = [f"{shot} shot" + (f" of {subject}" if subject else ""), how]
    text = " ".join(p for p in parts if p)
    if details := sig.get("requiredDetails"):
        text += " showing " + " or ".join(dict.fromkeys(details))
    text += f", at least {seconds:.1f} s long"  # no colour: the footage is graded afterwards
    notes = sig.get("notes")
    return (f"Needs {text}." + (f" In the original: {notes}" if notes else ""))[:MAX_MESSAGE]


def template_fit(project: dict[str, Any], cfg: MatchConfig) -> dict[str, Any]:
    """How well the uploads fit the template: whether to make the video, and what to add.
    `ok` needs no empty shot and at least `start_share` of the shots with suitable footage."""
    warnings = project["warnings"]
    empty = {w["layerId"] for w in warnings if w["code"] == "FOOTAGE_MISSING"}
    poor = empty | {w["layerId"] for w in warnings if w["message"].startswith(NOT_SUITABLE)}
    shots = [la for la in project["layers"] if la["type"] == "video_region" and "cutout" not in la]
    missing = [
        {
            "atMs": la["startMs"],
            "lengthMs": la["endMs"] - la["startMs"],
            "text": describe_needed(la).removeprefix("Needs ").split(", at least")[0],
        }
        for la in sorted(shots, key=lambda la: la["startMs"])
        if la["id"] in poor
    ]
    share = (len(shots) - len(missing)) / max(1, len(shots))
    return {
        "ok": share >= cfg.start_share and not any(la["id"] in empty for la in shots),
        "percent": int(share * 100),
        "needPercent": round(cfg.start_share * 100),
        "suitable": len(shots) - len(missing),
        "shots": len(shots),
        "missing": missing,
    }


_KIND = {"person": "person", "people": "group of people"}


def _adapt_cutouts(
    project: dict[str, Any],
    picks: dict[str, Candidate | None],
    cfg: MatchConfig,
    warnings: list[dict[str, str]],
) -> set[str]:
    """ADR 0004: a cut-out whose slot got a clip without a subject to cut out is dropped, and
    the user is told why in plain words (the shot itself still plays). Returns the dropped ids."""
    by_slot = {
        la["slot"]["slotId"]: la for la in project["layers"]
        if la["type"] == "video_region" and "cutout" not in la
    }  # fmt: skip
    dropped: set[str] = set()
    for layer in project["layers"]:
        slot_id = (
            layer.get("cutout", {}).get("continues") if layer["type"] == "video_region" else None
        )
        pick = picks.get(slot_id) if slot_id else None
        if pick is None or pick.needs is None or pick.needs >= cfg.needs_met:
            continue
        dropped.add(layer["id"])
        kind = _KIND.get(layer["cutout"]["subject"], "subject")
        warnings.append({
            "code": "EDIT_ADAPTED", "layerId": by_slot[slot_id]["id"],
            "message": f"The clip chosen for this shot has no clear {kind} big enough to cut out, "
            "so it plays without the cut-out (the subject stepping out in front). Choose a clip "
            f"with a {kind} in it to get the cut-out back.",
        })  # fmt: skip
    return dropped


NOT_SUITABLE = "Not suitable video for this shot. "


def looks_unlike(pick: Candidate, slot_id: str, refs: Vectors | None, floor: float) -> bool:
    """No picture of the reference shot resembles the pick. Unknown without both embeddings."""
    names = (f"{slot_id}_{part}" for part in ("start", "mid", "end"))
    known = [refs[n] for n in names if refs and n in refs]
    if pick.look is None or not known:
        return False
    return max(float(v @ pick.look) for v in known) < floor


def alike_windows(
    candidates: dict[str, list[Candidate]], refs: Vectors | None, cfg: MatchConfig
) -> dict[str, list[Candidate]]:
    """Each shot's windows that look like its reference shot: those `look_margin` clear of the
    line `looks_unlike` reports, else those over the line, else all of them (the pick is then
    reported, and the user may override). So "Not suitable video" means nothing on offer was
    suitable: the search does not weigh that line and took windows just under it with hundreds
    over it on offer."""

    def over(slot_id: str, options: list[Candidate], line: float) -> list[Candidate]:
        return [c for c in options if not looks_unlike(c, slot_id, refs, line)]

    line = cfg.unsuitable_look
    return {
        slot_id: over(slot_id, options, line + cfg.look_margin)
        or over(slot_id, options, line)
        or options
        for slot_id, options in candidates.items()
    }


def fill_project(
    template: dict[str, Any],
    assets: list[FootageAsset],
    picks: dict[str, Candidate | None],
    cfg: MatchConfig,
    project_id: str = "matched",
    crops: dict[str, dict[str, float]] | None = None,
    refs: Vectors | None = None,
) -> tuple[dict[str, Any], MatchSummary]:
    """Pure: template + footage + assignment → project and a summary of the outcome. `crops`
    (slotId → source-relative crop, fit.subject_crop) reframes slots onto their subject."""
    project = copy.deepcopy(template)
    project["kind"] = "project"
    project["id"] = project_id
    project["provenance"] = {**project["provenance"], "templateId": template["id"]}
    project["assets"] = [
        {
            "id": a.id,
            "kind": "video",
            "durationMs": a.duration_ms,
            "width": a.width,
            "height": a.height,
            "fps": a.fps,
            "uri": a.uri,
            "hdr": a.hdr,
        }
        for a in assets
    ]
    warnings: list[dict[str, str]] = list(project.get("warnings", []))
    dropped = _adapt_cutouts(project, picks, cfg, warnings)
    project["layers"] = [la for la in project["layers"] if la["id"] not in dropped]
    good = usable = missing = cutouts = 0
    for layer in project["layers"]:
        if layer["type"] != "video_region":
            continue
        slot = layer["slot"]
        slot["source"] = None
        if "cutout" in layer:
            cutouts += 1
            warnings.append(
                {
                    "code": "FOOTAGE_MISSING",
                    "layerId": layer["id"],
                    "message": "Cut-out left empty: no subject to cut out was found in the clip "
                    "its shot uses at that moment (or that shot is empty).",
                }
            )
            continue
        pick = picks.get(slot["slotId"])
        if pick is None:
            missing += 1
            gate = "Insufficient suitable footage. Please upload more videos. "
            warnings.append(
                {
                    "code": "FOOTAGE_MISSING",
                    "layerId": layer["id"],
                    "message": (gate + describe_needed(layer))[:MAX_MESSAGE],
                }
            )
            continue
        slot["source"] = {
            "assetId": pick.window.asset_id,
            "inMs": pick.window.in_ms,
            "outMs": pick.window.out_ms,
        }
        crop = pick.crop or (crops or {}).get(slot["slotId"])
        if crop is not None:
            slot["source"]["crop"] = crop
        if pick.stabilization is not None:
            slot["source"]["stabilize"] = pick.stabilization.to_json()
        flash = layer["endMs"] - layer["startMs"] < cfg.unjudged_ms
        if not flash and looks_unlike(pick, slot["slotId"], refs, cfg.unsuitable_look):
            usable += 1
            warnings.append(
                {
                    "code": "FOOTAGE_WEAK",
                    "layerId": layer["id"],
                    "message": (NOT_SUITABLE + describe_needed(layer))[:MAX_MESSAGE],
                }
            )
        elif pick.motion_mismatch is not None:
            usable += 1
            warnings.append(
                {"code": "FOOTAGE_WEAK", "layerId": layer["id"], "message": pick.motion_mismatch}
            )
        elif pick.score >= cfg.good:
            good += 1
        else:
            usable += 1
            warnings.append(
                {
                    "code": "FOOTAGE_WEAK",
                    "layerId": layer["id"],
                    "message": "Usable but not ideal for this slot. "
                    + describe_needed(layer)[: MAX_MESSAGE - 40],
                }
            )
    project["warnings"] = warnings
    refresh_upscale_warnings(project)
    return project, MatchSummary(good, usable, missing, cutouts, len(dropped))


def continue_adjacent_shots(project: dict[str, Any], shots: Iterable[Shot]) -> int:
    """Fill an empty full-frame slot using a continuous interval in the previous shot."""
    layers = [layer for layer in project["layers"] if layer["type"] == "video_region"]
    anchors = {layer.get("cutout", {}).get("continues") for layer in layers if layer.get("cutout")}
    primary = sorted(
        (layer for layer in layers if not layer.get("cutout")), key=lambda layer: layer["startMs"]
    )
    source_shots = list(shots)
    adapted = set()
    for previous, layer in pairwise(primary):
        source = previous["slot"]["source"]
        keys = layer["geometry"]["keyframes"]
        signature = layer["slot"].get("signature", {})
        if (
            layer["slot"]["source"] is not None
            or source is None
            or previous["id"] in adapted
            or signature.get("shotType") == "extreme_close"
            or signature.get("requiredDetails")
            or layer["slot"]["slotId"] in anchors
            or previous.get("zIndex", 0) != layer.get("zIndex", 0)
            or layer["geometry"] != previous["geometry"]
            or len(keys) != 1
            or (keys[0]["x"], keys[0]["y"], keys[0]["w"], keys[0]["h"]) != (0, 0, 1, 1)
            or not previous["startMs"] < layer["startMs"] <= previous["endMs"] < layer["endMs"]
            or previous.get("effects")
            or layer.get("effects")
            or previous.get("timeMap")
            or layer.get("timeMap")
            or "stabilize" in source
            or source["outMs"] - source["inMs"] != previous["endMs"] - previous["startMs"]
        ):
            continue
        start = source["inMs"] + layer["startMs"] - previous["startMs"]
        end = start + layer["endMs"] - layer["startMs"]
        if not any(
            shot.asset_id == source["assetId"]
            and shot.start_ms <= source["inMs"] < end <= shot.end_ms
            for shot in source_shots
        ):
            continue
        layer["slot"]["source"] = {**source, "inMs": start, "outMs": end}
        adapted.add(layer["id"])
        project["warnings"].append(
            {
                "code": "EDIT_ADAPTED",
                "layerId": layer["id"],
                "message": "Extended the adjacent shot to keep the sequence continuous.",
            }
        )
    if adapted:
        project["warnings"] = [
            warning
            for warning in project["warnings"]
            if not (warning["code"] == "FOOTAGE_MISSING" and warning.get("layerId") in adapted)
        ]
        refresh_upscale_warnings(project)
    return len(adapted)


def preroll_warm_flashes(project: dict[str, Any], shots: list[Shot]) -> int:
    """Reveal real footage under a generated flash when the incoming shot has a handle."""
    videos = sorted(
        (layer for layer in project["layers"] if layer["type"] == "video_region"),
        key=lambda layer: layer["startMs"],
    )
    anchors = {layer.get("cutout", {}).get("continues") for layer in videos}
    count = 0
    for flash in project["layers"]:
        if flash["type"] != "shape" or not flash["id"].startswith("warm_flash_"):
            continue
        opacity = flash.get("tracks", {}).get("opacity")
        if not opacity or opacity[0]["tMs"] != 0:
            continue
        start = flash["startMs"]
        incoming = next((layer for layer in videos if layer["startMs"] > start), None)
        if incoming is None or incoming["startMs"] >= flash["endMs"]:
            continue
        if any(layer["startMs"] <= start < layer["endMs"] for layer in videos):
            continue
        slot = incoming["slot"]
        source = slot["source"]
        keys = incoming["geometry"]["keyframes"]
        if (
            source is None
            or slot["slotId"] in anchors
            or any(
                incoming.get(key)
                for key in ("cutout", "effects", "mask", "tracks", "presets", "timeMap")
            )
            or len(keys) != 1
            or (keys[0]["x"], keys[0]["y"], keys[0]["w"], keys[0]["h"]) != (0, 0, 1, 1)
            or "stabilize" in source
            or source["outMs"] - source["inMs"] != incoming["endMs"] - incoming["startMs"]
        ):
            continue
        handle = incoming["startMs"] - start
        new_in = source["inMs"] - handle
        if not any(
            shot.asset_id == source["assetId"]
            and shot.start_ms <= new_in
            and source["outMs"] <= shot.end_ms
            for shot in shots
        ):
            continue
        incoming["startMs"] = start
        incoming.pop("startBeat", None)
        source["inMs"] = new_in
        slot["signature"]["minContinuousMs"] = incoming["endMs"] - start
        opacity[0].update(v=0.35, ease="linear")
        for key in opacity[1:]:
            key["v"] = min(key["v"], 0.85)
        count += 1
    return count


_WHY = {
    "unlinked": "in the original it shows a subject that is not from any of the template's "
    "shots, so there is nothing of yours to cut out",
    "no_slot": "its shot was left empty",
    "no_subject": "the clip has no clear subject to cut out at that moment",
    "wrong_shape": "the only subjects in the chosen clip are cut off by the frame or are not the "
    "shape of the original's (a row of rooftops for a lamppost)",
    "off_title": "the subject in the chosen clip does not stand in front of the title as in the "
    "original, so the title would not appear behind them",
    "small_subject": "the subject is much smaller in the chosen clip than in the original, so "
    "the cut-out would not stand out; a closer shot where the person fills most of the frame "
    "would",
    "doubled": "another shot on screen already shows a person, so it would look like the same "
    "person twice",
    "bad_matte": "the subject could not be separated cleanly from the background",
    "context_mismatch": "the foreground subject and the background show incompatible settings",
}


def refused_at_the_cut(
    project: dict[str, Any], unmade: dict[str, str]
) -> dict[str, tuple[str, int, int]]:
    """Slot id → its source window, for cut-outs refused on the frames themselves (too small,
    no clean matte): the search can do better without that window."""
    layers = {la["id"]: la for la in project["layers"]}
    slots = {la["slot"]["slotId"]: la for la in project["layers"]
             if la["type"] == "video_region" and "cutout" not in la}  # fmt: skip
    out = {}
    for layer_id, why in unmade.items():
        anchor = slots.get(layers[layer_id]["cutout"].get("continues", ""))
        src = anchor["slot"]["source"] if anchor else None
        if (
            why in ("small_subject", "off_title", "wrong_shape", "bad_matte", "no_subject")
            and src
            and anchor
        ):
            out[anchor["slot"]["slotId"]] = (src["assetId"], src["inMs"], src["outMs"])
    return out


def drop_unmade_cutouts(project: dict[str, Any], unmade: dict[str, str]) -> int:
    """Cut-outs that were not made leave the project (an empty layer would render as a
    placeholder); the slot they continue says why, in plain words (EDIT_ADAPTED)."""
    layers = {la["id"]: la for la in project["layers"]}
    by_slot = {la["slot"]["slotId"]: la["id"] for la in project["layers"]
               if la["type"] == "video_region" and "cutout" not in la}  # fmt: skip
    for layer_id, why in unmade.items():
        cut = layers[layer_id]
        anchor = by_slot.get(cut["cutout"].get("continues", ""), layer_id)
        project["warnings"].append({
            "code": "EDIT_ADAPTED", "layerId": anchor,
            "message": f"A cut-out was left out here: {_WHY[why]}.",
        })  # fmt: skip
    project["layers"] = [la for la in project["layers"] if la["id"] not in unmade]
    resolved = set(unmade) | {
        la["id"] for la in project["layers"]
        if la.get("cutout") and la["slot"].get("source") is not None
    }  # fmt: skip
    project["warnings"] = [
        w for w in project["warnings"]
        if not (w["code"] == "FOOTAGE_MISSING" and w.get("layerId") in resolved)
    ]  # fmt: skip
    return len(unmade)


TELLING = (
    "off_title",
    "wrong_shape",
    "small_subject",
    "bad_matte",
    "context_mismatch",
    "doubled",
    "no_subject",
)


def telling_reason(seen: set[str], kept: str) -> str:
    """The reason to tell the user, from every attempt's refusal: a person big enough but
    beside the title (v32's opener) says more than "too small" from the attempt that was kept."""
    return next((why for why in TELLING if why in seen), kept)
