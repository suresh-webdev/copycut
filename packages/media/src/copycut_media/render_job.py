"""Render a project from the pieces of footage the phone uploaded (ADR 0005).

    python -m copycut_media.render_job --project P --bundle ZIP --out OUT.mp4 --renderer DIR

The phone keeps its videos; for a render it uploads, per used clip, ONE continuous piece cut
from the original (original quality, metadata stripped) covering every moment the project
uses, plus `manifest.json`: `{"pieces": [{"assetId", "startMs", "file"}]}` where `startMs` is
where the piece starts in the original. The project is rebased onto the pieces (`rebase`) and
rendered once. Untrusted input: fixed names only, every file probed first (§10). The caller
deletes the bundle, the pieces and the output once the phone has the MP4.
"""

from __future__ import annotations

import argparse
import copy
import json
import re
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from .final_render import render
from .limits import MediaLimits
from .probe import MediaRejected, probe

_FILE = re.compile(r"^clip_[0-9]{2,3}\.(mp4|mov|m4v)$")


def _used_assets(doc: dict[str, Any]) -> list[dict[str, Any]]:
    """Keep timeline inputs and their dependencies, not unused gallery choices."""
    assets: list[dict[str, Any]] = doc.get("assets", [])
    by_id = {asset["id"]: asset for asset in assets}
    needed = {
        source["assetId"]
        for layer in doc["layers"]
        if layer["type"] == "video_region" and (source := layer["slot"].get("source"))
    }
    if music := (doc.get("music") or {}).get("assetId"):
        needed.add(music)
    queue = list(needed)
    while queue:
        asset = by_id.get(queue.pop(), {})
        parent = (asset.get("derivedFrom") or {}).get("assetId")
        if parent and parent not in needed:
            needed.add(parent)
            queue.append(parent)
    return [asset for asset in assets if asset["id"] in needed]


def rebase(project: dict[str, Any], pieces: dict[str, tuple[int, str, int]]) -> dict[str, Any]:
    """Pure: the project with each clip replaced by its piece. `pieces`: assetId → (start of
    the piece in the original ms, piece file name, piece duration ms). Every slot (and anything
    derived from the clip) shifts by that start; a moment the piece does not cover is refused,
    never guessed (continuity: one asset, one continuous interval)."""
    doc = copy.deepcopy(project)
    doc["assets"] = _used_assets(doc)
    assets = {asset["id"]: asset for asset in doc["assets"]}
    frame = 1000 / float(doc["meta"]["fps"])  # probed durations can be a frame short
    for asset in doc.get("assets", []):
        if asset["id"] in pieces:
            _, name, duration = pieces[asset["id"]]
            asset["uri"], asset["durationMs"] = name, duration
        parent = asset.get("derivedFrom")
        if parent and parent["assetId"] in pieces:
            parent["offsetMs"] -= pieces[parent["assetId"]][0]
    for layer in doc["layers"]:
        src = layer.get("slot", {}).get("source") if layer["type"] == "video_region" else None
        if src is None:
            continue
        piece = pieces.get(src["assetId"])
        asset = assets.get(src["assetId"], {})
        parent = asset.get("derivedFrom")
        if asset.get("matteFrames"):
            colour = pieces.get(parent["assetId"]) if parent else None
            if colour is None:
                raise ValueError("the original clip for a matte has no uploaded piece")
            offset = parent["offsetMs"]  # already rebased above
            if offset < 0 or offset + src["outMs"] > colour[2] + frame:
                raise ValueError("an uploaded piece does not cover the matte colour frames")
        if piece is None:
            if parent:
                continue  # the derived asset stays on its own clock
            raise ValueError("a used clip has no uploaded piece")
        start, _, duration = piece
        src["inMs"] -= start
        src["outMs"] -= start
        if src["inMs"] < 0 or src["outMs"] > duration + frame:
            raise ValueError("an uploaded piece does not cover a slot")
    return doc


def stage_soundtrack(project: dict[str, Any], soundtrack: Path, media: Path) -> None:
    """Attach server-selected audio; neither project JSON nor the uploaded ZIP chooses the path."""
    music = project.get("music") or {}
    if music.get("assetId") is not None:
        raise ValueError("project already has a soundtrack")
    info = probe(soundtrack, MediaLimits.load())
    if info.kind != "audio" or not info.audio_codec or not info.duration_ms:
        raise ValueError("approved soundtrack must be audio only")
    offset = music.get("offsetMs", 0)
    if (
        type(offset) is not int
        or offset < 0
        or offset + project["meta"]["durationMs"] > info.duration_ms
    ):
        raise ValueError("approved soundtrack does not cover the edit")
    # The bundle accepts only clip_*.mp4/mov/m4v and manifest.json. Keep audio separate.
    suffix = soundtrack.suffix.lower()
    if suffix not in {".m4a", ".wav", ".mp3", ".aac"}:
        raise ValueError("unsupported approved soundtrack extension")
    uri = f"template_soundtrack{suffix}"
    asset_id = "template_soundtrack"
    assets = project.setdefault("assets", [])
    taken = {asset["id"] for asset in assets}
    while asset_id in taken:
        asset_id += "_"
    shutil.copyfile(soundtrack, media / uri)
    assets.append({"id": asset_id, "kind": "audio", "uri": uri, "durationMs": info.duration_ms})
    project["music"] = {**music, "assetId": asset_id}


def with_watermark(project: dict[str, Any]) -> dict[str, Any]:
    """Return a delivery-only copy with the brand above every template layer."""
    layers = project["layers"]
    used = {layer["id"] for layer in layers}
    base_id, index = "copycut_export_brand", 1
    while base_id in used or f"{base_id}_plate" in used:
        index += 1
        base_id = f"copycut_export_brand_{index}"

    width, height = (int(project["meta"][k]) for k in ("width", "height"))
    short = min(width, height)
    badge_w, badge_h = 0.265 * short / width, 0.052 * short / height
    x, y = 1 - 0.055 * short / width - badge_w, 0.865 - badge_h / 2
    z = max((layer.get("zIndex", 0) for layer in layers), default=0) + 1
    span = {"startMs": 0, "endMs": project["meta"]["durationMs"]}
    plate = {
        **span,
        "id": f"{base_id}_plate",
        "type": "shape",
        "zIndex": z,
        "geometry": {"keyframes": [{"tMs": 0, "x": x, "y": y, "w": badge_w, "h": badge_h}]},
        "fill": {"kind": "solid", "color": "#111111"},
        "tracks": {"opacity": [{"tMs": 0, "v": 0.62, "ease": "hold"}]},
    }
    mark = {
        **span,
        "id": base_id,
        "type": "text",
        "zIndex": z + 1,
        "text": "Made with CopyCut",
        "editable": False,
        "position": {"x": x + badge_w / 2, "y": y + badge_h / 2},
        "style": {
            "fontFamily": "Arial",
            "weight": 700,
            "sizeRel": 0.023 * short / height,
            "color": "#FFFFFF",
        },
    }
    return {**project, "layers": [*layers, plate, mark]}


def unpack(
    bundle: Path, into: Path, *, preview_dimensions: dict[str, tuple[int, int]] | None = None
) -> dict[str, tuple[int, str, int]]:
    """Extract and probe pieces; preview callers can collect probed upright dimensions."""
    limits = MediaLimits.load()
    with zipfile.ZipFile(bundle) as z:
        names = [i.filename for i in z.infolist()]
        if "manifest.json" not in names or any(
            n != "manifest.json" and not _FILE.match(n) for n in names
        ):
            raise ValueError("unexpected file in bundle")
        # sizes before writing anything: a zip can expand far beyond its own size
        if any(i.file_size > limits.max_size_bytes for i in z.infolist()):
            raise ValueError("a piece is too large")
        z.extractall(into)  # names checked above: plain file names only
    manifest = json.loads((into / "manifest.json").read_text("utf-8"))
    pieces: dict[str, tuple[int, str, int]] = {}
    for p in manifest.get("pieces", []):
        name = str(p["file"])
        if not _FILE.match(name) or not (into / name).is_file():
            raise ValueError("a piece is missing")
        info = probe(into / name, limits)  # untrusted media: limits first (§10)
        if info.kind != "video" or not info.duration_ms:
            raise ValueError("a piece is not a video")
        asset_id = str(p["assetId"])
        if preview_dimensions is not None:
            if not info.width or not info.height:
                raise ValueError("a preview piece has no dimensions")
            preview_dimensions[asset_id] = (info.width, info.height)
        pieces[asset_id] = (int(p["startMs"]), name, int(info.duration_ms))
    return pieces


def main() -> None:
    ap = argparse.ArgumentParser(description="Render a project from uploaded pieces.")
    ap.add_argument("--project", type=Path, required=True)
    ap.add_argument("--bundle", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--renderer", type=Path, required=True)
    ap.add_argument("--preview", action="store_true", help="local half-size preview from pieces")
    ap.add_argument("--soundtrack", type=Path, help="trusted local audio selected by the server")
    args = ap.parse_args()
    loaded: dict[str, Any] = json.loads(args.project.read_text("utf-8"))
    dimensions: dict[str, tuple[int, int]] | None = {} if args.preview else None
    with tempfile.TemporaryDirectory(prefix="copycut-pieces-") as tmp:
        media = Path(tmp)
        try:
            parts = unpack(args.bundle, media, preview_dimensions=dimensions)
            project = rebase(loaded.get("project", loaded), parts)
            if args.soundtrack is not None:
                stage_soundtrack(project, args.soundtrack, media)
        except (ValueError, KeyError, TypeError, zipfile.BadZipFile, MediaRejected) as e:
            raise SystemExit(f"rejected: {e}") from None
        if dimensions is not None:
            for asset in project["assets"]:
                if asset["id"] in dimensions:
                    asset["width"], asset["height"] = dimensions[asset["id"]]
            render(project, media, args.out, args.renderer, preview=True)
        else:
            render(with_watermark(project), media, args.out, args.renderer)


if __name__ == "__main__":
    main()
