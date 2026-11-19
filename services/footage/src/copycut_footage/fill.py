"""Turn an assignment into a project (CLAUDE.md §5.2 steps 7-8).

Per slot (ADR 0004): good match → use · weaker fit → use and say so · no window passed the
quality gate (match.build_candidates) → leave the slot empty and tell the user, in plain
language, what footage is missing. Unlike content, bad footage is never forced into a slot; the
user can still fill it by hand in the editor.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any

from copycut_schema import refresh_upscale_warnings

from .assign import Candidate
from .config import MatchConfig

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
    text += f", at least {seconds:.1f} s long"  # no colour: the footage is graded afterwards
    notes = sig.get("notes")
    return (f"Needs {text}." + (f" In the original: {notes}" if notes else ""))[:MAX_MESSAGE]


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


def fill_project(
    template: dict[str, Any],
    assets: list[FootageAsset],
    picks: dict[str, Candidate | None],
    cfg: MatchConfig,
    project_id: str = "matched",
    crops: dict[str, dict[str, float]] | None = None,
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
            seconds = (layer["endMs"] - layer["startMs"]) / 1000
            gate = (f"None of your clips has a sharp, well-exposed, steady shot of at least "
                    f"{seconds:.1f} s for this slot. ")  # fmt: skip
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
        if crops and slot["slotId"] in crops:
            slot["source"]["crop"] = crops[slot["slotId"]]
        if pick.score >= cfg.good:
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
