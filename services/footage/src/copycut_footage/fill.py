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


def fill_project(
    template: dict[str, Any],
    assets: list[FootageAsset],
    picks: dict[str, Candidate | None],
    cfg: MatchConfig,
    project_id: str = "matched",
) -> tuple[dict[str, Any], MatchSummary]:
    """Pure: template + footage + assignment → project and a summary of the outcome."""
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
                    "message": "Cut-out left empty: separating a subject from your footage is "
                    "not available yet.",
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
    return project, MatchSummary(good, usable, missing, cutouts)
