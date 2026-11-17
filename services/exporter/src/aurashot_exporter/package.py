"""Editor export package (CLAUDE.md §5.6): one zip a user unpacks and opens in Resolve/Premiere.

timeline.fcpxml / timeline.xml / timeline.otio
overlays/overlay.mov   ProRes 4444 + alpha: background matte, text, cut-outs, effects
media/                 original files of the footage and music the timeline uses
text.txt               every text layer with its timecode, for retyping
project.json           the master JSON
reference.mp4          the finished render, to compare against
"""

from __future__ import annotations

import argparse
import json
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any

import opentimelineio as otio

from aurashot_media.final_render import media_path, output_size, render
from aurashot_schema.validate import check_project

from .timecode import exact_rate, ms_to_frame
from .timeline import OVERLAY_PATH, build_timeline, exports_as_clip, write_timelines

# Already-compressed media is stored, not deflated again.
_STORED = {".mp4", ".mov", ".m4a", ".mp3", ".aac", ".webm", ".jpg", ".jpeg", ".png", ".heic"}


def overlay_project(project: dict[str, Any]) -> dict[str, Any]:
    """The project the overlay is rendered from: only assets drawn INTO the overlay remain, so
    footage the editor gets as clips is never decoded (or tone-mapped) for it."""
    used = {
        la["slot"]["source"]["assetId"]
        for la in project["layers"]
        if la["type"] == "video_region" and la["slot"].get("source") and not exports_as_clip(la)
    }
    pruned: dict[str, Any] = json.loads(json.dumps(project))
    pruned["assets"] = [a for a in pruned.get("assets", []) if a["id"] in used]
    if pruned.get("music"):
        pruned["music"]["assetId"] = None
    return pruned


def timeline_assets(project: dict[str, Any]) -> list[dict[str, Any]]:
    """Assets the timeline references: clip-exported footage and the soundtrack."""
    used = {la["slot"]["source"]["assetId"] for la in project["layers"] if exports_as_clip(la)}
    music_id = (project.get("music") or {}).get("assetId")
    return [a for a in project.get("assets", []) if a["id"] in used or a["id"] == music_id]


def text_sheet(project: dict[str, Any]) -> str:
    fps = float(project["meta"]["fps"])
    rate = float(exact_rate(fps))

    def tc(ms: int) -> str:
        return str(
            otio.opentime.to_timecode(otio.opentime.RationalTime(ms_to_frame(ms, fps), rate), rate)
        )

    lines = ["Text layers, in timeline timecode (HH:MM:SS:FF). Retype them in your editor.", ""]
    texts = sorted(
        (la for la in project["layers"] if la["type"] == "text"), key=lambda la: la["startMs"]
    )
    for layer in texts:
        style = layer.get("style", {})
        lines += [
            f"{tc(layer['startMs'])} - {tc(layer['endMs'])}  {layer['id']}"
            f"  ({style.get('fontFamily', '')}, {style.get('color', '')})",
            layer["text"],
            "",
        ]
    graded = [
        (la, e["params"])
        for la in project["layers"]
        if exports_as_clip(la)
        for e in la.get("effects", [])
        if e["type"] == "color_grade"
    ]
    if graded:
        lines += [
            "Colour looks. These clips are in the timeline UNGRADED (originals); reference.mp4",
            "shows the look. Re-create it in your editor if you want it.",
            "",
        ]
        for layer, params in sorted(graded, key=lambda g: g[0]["startMs"]):
            lines.append(
                f"{tc(layer['startMs'])} - {tc(layer['endMs'])}  {layer['slot']['slotId']}"
                f"  look={params.get('look')} strength={params.get('strength')}"
            )
        lines.append("")
    return "\n".join(lines)


def build_package(
    project: dict[str, Any], media_dir: Path, out_zip: Path, renderer_dir: Path
) -> None:
    issues = check_project(project)
    if issues:
        raise ValueError(f"project is invalid ({len(issues)} issues)")
    if project.get("kind") != "project":
        raise ValueError("only filled projects can be exported, not templates")
    width, height = output_size(project)
    out_zip = out_zip.resolve()
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="aurashot-export-", dir=out_zip.parent) as temp:
        root = Path(temp) / "package"
        timeline = build_timeline(project)
        write_timelines(timeline, root, width, height)
        render(project, media_dir, root / "reference.mp4", renderer_dir)
        render(overlay_project(project), media_dir, root / OVERLAY_PATH, renderer_dir, overlay=True)
        for asset in timeline_assets(project):
            source, relative = media_path(media_dir, asset["uri"])
            target = root / "media" / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        (root / "text.txt").write_text(text_sheet(project), "utf-8")
        (root / "project.json").write_text(json.dumps(project, indent=2), "utf-8")
        partial = out_zip.with_suffix(".partial")
        with zipfile.ZipFile(partial, "w", allowZip64=True) as archive:
            for file in sorted(p for p in root.rglob("*") if p.is_file()):
                kind = (
                    zipfile.ZIP_STORED if file.suffix.lower() in _STORED else zipfile.ZIP_DEFLATED
                )
                archive.write(file, file.relative_to(root).as_posix(), compress_type=kind)
        partial.replace(out_zip)
    clips = sum(1 for la in project["layers"] if exports_as_clip(la))
    print(f"export: ok clips={clips} tracks={len(timeline.tracks)} width={width} height={height}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the editor export package (zip).")
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--media", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--renderer", type=Path, required=True)
    args = parser.parse_args()
    loaded: dict[str, Any] = json.loads(args.project.read_text("utf-8"))
    build_package(loaded.get("project", loaded), args.media, args.out, args.renderer)


if __name__ == "__main__":
    main()
