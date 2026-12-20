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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--template", required=True, type=Path)
    parser.add_argument("--project", required=True, type=Path)
    args = parser.parse_args()
    key = json.loads(args.template.read_text("utf-8"))
    loaded = json.loads(args.project.read_text("utf-8"))
    result = coverage(key, loaded.get("project", loaded))
    print(json.dumps(asdict(result), indent=2))
    raise SystemExit(1 if result.empty or result.absent or result.unmasked else 0)


if __name__ == "__main__":
    main()
