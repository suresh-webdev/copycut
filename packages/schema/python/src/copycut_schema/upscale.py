"""UPSCALE warnings (CLAUDE.md §6): footage enlarged more than MAX_UPSCALE is never silent."""

from __future__ import annotations

from typing import Any

Doc = dict[str, Any]

MAX_UPSCALE = 1.25  # CLAUDE.md §6: enlarging more than this needs a user-facing warning


def upscale_factor(doc: Doc, layer: Doc) -> float | None:
    """How much the slot's footage is enlarged at its largest box (same maths as the renderer)."""
    source = layer.get("slot", {}).get("source")
    if source is None:
        return None
    asset = next((a for a in doc.get("assets", []) if a["id"] == source["assetId"]), None)
    if asset is None or not asset.get("width") or not asset.get("height"):
        return None
    crop = source.get("crop") or {"w": 1.0, "h": 1.0}
    frames = layer["geometry"]["keyframes"]
    width = max(k["w"] for k in frames) * doc["meta"]["width"]
    height = max(k["h"] for k in frames) * doc["meta"]["height"]
    if abs(layer["geometry"].get("sourceTurn") or 0) == 90:
        width, height = height, width
    sx = width / (crop["w"] * asset["width"])
    sy = height / (crop["h"] * asset["height"])
    contain = layer["geometry"].get("fit") == "contain"
    zoom = source.get("stabilize", {}).get("zoom", 1)
    return float((min(sx, sy) if contain else max(sx, sy)) * zoom)


def refresh_upscale_warnings(doc: Doc) -> None:
    """Recompute UPSCALE warnings (CLAUDE.md §6: never enlarge > MAX_UPSCALE silently)."""
    warnings = [w for w in doc.get("warnings", []) if w.get("code") != "UPSCALE"]
    for layer in doc["layers"]:
        if layer["type"] != "video_region":
            continue
        factor = upscale_factor(doc, layer)
        if factor is not None and factor > MAX_UPSCALE:
            warnings.append(
                {
                    "code": "UPSCALE",
                    "layerId": layer["id"],
                    "message": f"This clip is enlarged {factor:.1f}x to fill its frame and may "
                    "look soft. Use a higher-resolution clip, or one shot in the same "
                    "orientation as the template, or zoom in less.",
                }
            )
    doc["warnings"] = warnings
