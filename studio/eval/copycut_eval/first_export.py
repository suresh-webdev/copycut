"""Report first-export diagnostics from an analyzed template and a matched project."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from .export_scan import compare_reference, scan


def video_layers(document: dict[str, Any]) -> list[dict[str, Any]]:
    return [layer for layer in document["layers"] if layer["type"] == "video_region"]


def summarize(template: dict[str, Any], project: dict[str, Any]) -> dict[str, Any]:
    expected = video_layers(template)
    actual = video_layers(project)
    primary = [layer["id"] for layer in expected if not layer.get("cutout")]
    filled = {layer["id"] for layer in actual if layer["slot"]["source"] is not None}
    missing = [layer_id for layer_id in primary if layer_id not in filled]
    warnings = project.get("warnings", [])
    weak_ids = {warning.get("layerId") for warning in warnings if warning["code"] == "FOOTAGE_WEAK"}
    weak = [layer_id for layer_id in primary if layer_id in weak_ids and layer_id in filled]
    shots = []
    for layer in sorted(actual, key=lambda entry: entry["startMs"]):
        if not layer.get("cutout"):
            shots.append(
                {
                    "layer_id": layer["id"],
                    "start_ms": layer["startMs"],
                    "end_ms": layer["endMs"],
                    "source": layer["slot"]["source"],
                }
            )
    usage = Counter(shot["source"]["assetId"] for shot in shots if shot["source"] is not None)
    return {
        "template": template["id"],
        "primary_slots": len(primary),
        "filled_primary_slots": len(primary) - len(missing),
        "missing_primary_layers": missing,
        "weak_primary_layers": weak,
        "source_slots_per_asset": dict(sorted(usage.items())),
        "shot_intervals": shots,
        "reference_cutout_layers": sum(bool(layer.get("cutout")) for layer in expected),
        "filled_cutout_layers": sum(
            bool(layer.get("cutout")) and layer["slot"]["source"] is not None for layer in actual
        ),
        "warning_counts": dict(sorted(Counter(warning["code"] for warning in warnings).items())),
        "review_items": [
            warning
            for warning in warnings
            if warning["code"] in {"UNSUPPORTED_EFFECT", "EDIT_ADAPTED", "FONT_APPROXIMATED"}
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--pair",
        nargs=2,
        action="append",
        type=Path,
        required=True,
        metavar=("TEMPLATE", "PROJECT"),
    )
    parser.add_argument("--render", action="append", type=Path, help="one MP4 per pair, in order")
    parser.add_argument(
        "--reference", action="append", type=Path,
        help="one aligned source reel per render, in order",
    )  # fmt: skip
    args = parser.parse_args()
    if args.render and len(args.render) != len(args.pair):
        parser.error("--render must be supplied once per --pair")
    if args.reference and (not args.render or len(args.reference) != len(args.render)):
        parser.error("--reference requires one aligned source per --render")
    reports = []
    for (template, project), render, reference in zip(
        args.pair,
        args.render or [None] * len(args.pair),
        args.reference or [None] * len(args.pair),
        strict=True,
    ):
        document = json.loads(project.read_text())
        report = summarize(json.loads(template.read_text()), document)
        if render is not None:
            report["export"] = scan(render, document)
            if reference is not None:
                compare_reference(report["export"], scan(reference, {"layers": []}))
        reports.append(report)
    print(json.dumps(reports, indent=2))
    exports = [report.get("export", {}) for report in reports]
    if any("error" in item or "error" in item.get("reference", {}) for item in exports):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
