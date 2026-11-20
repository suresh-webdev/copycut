"""Report first-export diagnostics from an analyzed template and a matched project."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any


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
    return {
        "template": template["id"],
        "primary_slots": len(primary),
        "filled_primary_slots": len(primary) - len(missing),
        "missing_primary_layers": missing,
        "weak_primary_layers": weak,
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
    args = parser.parse_args()
    reports = [
        summarize(json.loads(template.read_text()), json.loads(project.read_text()))
        for template, project in args.pair
    ]
    print(json.dumps(reports, indent=2))


if __name__ == "__main__":
    main()
