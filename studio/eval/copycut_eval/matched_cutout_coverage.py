"""Audit whether a catalog template's authored subject cutouts have bound media."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass(slots=True)
class Coverage:
    authored: int = 0
    bound: list[str] = field(default_factory=list)
    empty: list[str] = field(default_factory=list)
    absent: list[str] = field(default_factory=list)
    unmasked: list[str] = field(default_factory=list)


def coverage(template: dict[str, Any], project: dict[str, Any]) -> Coverage:
    """Match layer IDs across a footage swap; asset binding is not visual matte validation."""
    assets = {a["id"]: a for a in project.get("assets", [])}
    layers = {layer["id"]: layer for layer in project["layers"]}
    result = Coverage()
    for layer in template["layers"]:
        if layer["type"] != "video_region" or "cutout" not in layer:
            continue
        result.authored += 1
        layer_id = layer["id"]
        actual = layers.get(layer_id)
        if actual is None or actual["type"] != "video_region" or "cutout" not in actual:
            result.absent.append(layer_id)
            continue
        source = actual["slot"].get("source")
        if source is None:
            result.empty.append(layer_id)
            continue
        asset = assets.get(source["assetId"], {})
        if not asset.get("uri") or not (asset.get("alpha") or asset.get("matteFrames")):
            result.unmasked.append(layer_id)
            continue
        result.bound.append(layer_id)
    return result


def piece_windows(project: dict[str, Any], handle_ms: int = 500) -> dict[str, Any]:
    """Audit fixed-time subject cuts against Android's current continuous upload slices."""
    if handle_ms < 0:
        raise ValueError("piece handle must be nonnegative")
    assets = {a["id"]: a for a in project.get("assets", [])}
    clips = [layer for layer in project["layers"] if layer["type"] == "video_region"]
    by_slot = {layer["slot"]["slotId"]: layer for layer in clips if "cutout" not in layer}
    used: dict[str, tuple[int, int]] = {}
    for layer in clips:
        if not (source := layer["slot"].get("source")):
            continue
        key = source["assetId"]
        if key not in assets or assets[key].get("derivedFrom"):
            continue
        start, end = source["inMs"], source["outMs"]
        lo, hi = used.get(key, (start, end))
        used[key] = min(lo, start), max(hi, end)

    findings = {}
    for layer in clips:
        if "cutout" not in layer:
            continue
        row: dict[str, Any] = {"status": "unlinked"}
        findings[layer["id"]] = row
        anchor = by_slot.get(layer["cutout"].get("continues"))
        if anchor is None or not (source := anchor["slot"].get("source")):
            continue
        key = source["assetId"]
        if key not in used:
            continue
        offset = source["inMs"] - anchor["startMs"]
        wanted = layer["startMs"] + offset, layer["endMs"] + offset
        lo, hi = used[key]
        piece = max(0, lo - handle_ms), min(assets[key]["durationMs"], hi + handle_ms)
        row.update(
            status="covered" if piece[0] <= wanted[0] < wanted[1] <= piece[1] else "out_of_piece",
            neededMs=list(wanted),
            pieceMs=list(piece),
        )
    return findings


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--template", required=True, type=Path)
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument(
        "--piece-handles-ms",
        type=int,
        help="also audit preserved source timing, using the specified Android handle size",
    )
    args = parser.parse_args()
    key = json.loads(args.template.read_text("utf-8"))
    loaded = json.loads(args.project.read_text("utf-8"))
    project = loaded.get("project", loaded)
    result = coverage(key, project)
    report = asdict(result)
    if args.piece_handles_ms is not None:
        report["pieceWindows"] = piece_windows(project, args.piece_handles_ms)
    print(json.dumps(report, indent=2))
    raise SystemExit(1 if result.empty or result.absent or result.unmasked else 0)


if __name__ == "__main__":
    main()
