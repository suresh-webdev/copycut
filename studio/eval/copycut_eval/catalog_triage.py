"""Run the real profile-only matcher across the template catalog on one named gallery.

Run locally from the repo root. Output prioritizes device tests, not publication:
a good gallery fit cannot establish visual parity, soundtrack coverage, or Android behavior.
"""

from __future__ import annotations

import argparse
import json
import tempfile
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from typing import Any

from copycut_footage.config import MatchConfig
from copycut_footage.content import read_npz
from copycut_footage.fill import template_fit
from copycut_footage.match import match_profiles
from copycut_footage.match_job import clips_from, look_checkable, unpack
from copycut_schema import validate_project
from copycut_schema.migrate import migrate

from .matched_cutout_coverage import coverage


def assess(
    template: dict[str, Any],
    project: dict[str, Any],
    fit: dict[str, Any],
    look_checked: bool = True,
) -> dict[str, Any]:
    mattes = coverage(template, project)
    slots = [
        layer
        for layer in template["layers"]
        if layer["type"] == "video_region" and "cutout" not in layer
    ]
    actual = {layer["id"]: layer for layer in project["layers"]}
    timing_errors = []
    for before in slots:
        after = actual.get(before["id"])
        if after is None or any(before[k] != after.get(k) for k in ("startMs", "endMs")):
            timing_errors.append(before["id"])
    weak_ids = {
        warning["layerId"]
        for warning in project.get("warnings", [])
        if warning["code"] == "FOOTAGE_WEAK"
    }
    weak_shots = [layer["id"] for layer in slots if layer["id"] in weak_ids]
    blockers = []
    if not fit["ok"]:
        blockers.append("gallery_fit")
    if not look_checked:
        # without vectors on both sides unrelated footage scores a full fit: not a pass
        blockers.append("look_unchecked")
    if mattes.empty or mattes.absent or mattes.unmasked:
        blockers.append("cutout_binding")
    if timing_errors:
        blockers.append("main_shot_timing")
    return {
        "galleryFitPercent": fit["percent"],
        "mainShots": len(slots),
        "weakMainShots": weak_shots,
        "timingErrors": timing_errors,
        "cutouts": asdict(mattes),
        "blockers": blockers,
        "readyForDeviceTrial": not blockers,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--catalog", type=Path, default=Path("templates"))
    ap.add_argument("--profiles", type=Path, required=True)
    ap.add_argument("--gallery", required=True, help="display label for the one gallery under test")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    rows = []
    cfg = MatchConfig.load()
    with tempfile.TemporaryDirectory(prefix="profiles-", dir=args.out.resolve().parent) as tmp:
        root = Path(tmp)
        clips = clips_from(unpack(args.profiles, root), root)
        dimensions = Counter(prof.embeddings[0][1].numel() for _, prof in clips if prof.embeddings)
        for path in sorted(args.catalog.glob("*.json")):
            template = migrate(json.loads(path.read_bytes()))
            validate_project(template)
            if template["kind"] != "template":
                continue
            sidecar = path.with_suffix(".npz")
            if not sidecar.is_file():
                sidecar = args.catalog.parent / "build/embeddings" / sidecar.name
            refs = read_npz(sidecar) if sidecar.is_file() else None
            project, _, _ = match_profiles(template, clips, cfg, refs)
            validate_project(project)
            fit = template_fit(project, cfg)
            reference_dim = next(iter(refs.values())).numel() if refs else None
            row = {
                "template": path.stem,
                "referenceVectors": bool(refs),
                "clipsWithReferenceCompatibleVectors": (
                    dimensions[reference_dim] if reference_dim is not None else 0
                ),
            }
            row.update(assess(template, project, fit, look_checkable(clips, refs)))
            rows.append(row)
            print(path.stem, row["galleryFitPercent"], row["blockers"], flush=True)
    report = {
        "gallery": args.gallery,
        "clips": len(clips),
        "clipVisualVectorDimensions": dict(dimensions),
        "templates": len(rows),
        "notVerified": ["visual_fidelity", "audio", "android_device", "production_render"],
        "results": rows,
    }
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
