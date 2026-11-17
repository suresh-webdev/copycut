"""Match a folder of user videos to a template and write the filled project.

    python -m copycut_footage.match --footage DIR [--template FILE] [--music FILE] [--render]

Steps (CLAUDE.md §5.2): gate each file (ffprobe + limits) → analyse a small proxy → split into
continuous shots → candidate windows inside single shots → score → assign globally → project.
Output goes to `--out` (default build/match): project.json, props.json for the renderer, a
`public/` folder with the footage under neutral names, and with --render the finished MP4.

Local tool. Messages mention asset ids and rejection codes only, never file names.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from copycut_media import MediaLimits, MediaRejected, probe
from copycut_schema import validate_project

from .assign import Candidate, SlotSpec, assign
from .candidates import Shot, candidate_windows
from .config import MatchConfig
from .features import FrameFeat, analyze, scene_scores, split_shots
from .fill import FootageAsset, MatchSummary, fill_project
from .scoring import score_window, window_stats

REPO = Path(__file__).resolve().parents[4]
VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".mkv", ".webm"}


def build_candidates(
    template: dict[str, Any],
    shots: list[Shot],
    frames: dict[str, list[FrameFeat]],
    cfg: MatchConfig,
) -> tuple[list[SlotSpec], dict[str, list[Candidate]]]:
    """Every scored window for every normal slot (cut-out layers are not matched here)."""
    regions = [
        la for la in template["layers"] if la["type"] == "video_region" and "cutout" not in la
    ]
    regions.sort(key=lambda la: la["startMs"])
    slots: list[SlotSpec] = []
    out: dict[str, list[Candidate]] = {}
    for layer in regions:
        slot_id = layer["slot"]["slotId"]
        length = layer["endMs"] - layer["startMs"]
        signature = layer["slot"].get("signature", {})
        slots.append(SlotSpec(slot_id, length))
        scored: list[Candidate] = []
        for window in candidate_windows(shots, length, cfg.window_step_ms, cfg.handle_ms):
            stats = window_stats(frames[window.asset_id], window.in_ms, window.out_ms)
            if stats is not None:
                scored.append(Candidate(window, score_window(signature, stats, cfg), stats))
        out[slot_id] = scored
    return slots, out


def match(
    template: dict[str, Any], footage: list[Path], public: Path, cfg: MatchConfig
) -> tuple[dict[str, Any], MatchSummary]:
    limits = MediaLimits.load()
    public.mkdir(parents=True, exist_ok=True)
    assets: list[FootageAsset] = []
    shots: list[Shot] = []
    frames: dict[str, list[FrameFeat]] = {}
    for index, path in enumerate(footage, start=1):
        asset_id = f"clip_{index:02d}"
        try:
            info = probe(path, limits)
        except MediaRejected as rejected:
            print(f"{asset_id}: skipped ({rejected.code})")
            continue
        if info.kind != "video" or not info.duration_ms or not info.width or not info.height:
            print(f"{asset_id}: skipped (NOT_VIDEO)")
            continue
        uri = f"{asset_id}{path.suffix.lower()}"
        shutil.copyfile(path, public / uri)
        frames[asset_id] = analyze(path, cfg.fps, cfg.proxy_width)
        cuts = scene_scores(path, cfg.proxy_width)  # every frame, so no cut is missed
        found = split_shots(asset_id, cuts, info.duration_ms, cfg.scene_threshold, cfg.min_shot_ms)
        shots += found
        assets.append(
            FootageAsset(
                asset_id,
                info.duration_ms,
                info.width,
                info.height,
                info.fps or 30.0,
                uri,
                info.hdr,
            )
        )
        print(f"{asset_id}: {info.duration_ms / 1000:.1f} s, {len(found)} shot(s)")
    if not assets:
        raise SystemExit("no usable video files found")
    slots, candidates = build_candidates(template, shots, frames, cfg)
    project, summary = fill_project(template, assets, assign(slots, candidates, cfg), cfg)
    return project, summary


def main() -> None:
    ap = argparse.ArgumentParser(description="Fill a template from a folder of videos.")
    ap.add_argument("--footage", type=Path, required=True, help="folder of video files")
    ap.add_argument("--template", type=Path, default=REPO / "templates/himachal_v1.json")
    ap.add_argument(
        "--music", type=Path, default=None,
        help="soundtrack, or a video whose audio track is used (e.g. the reference Reel); "
        "must be yours to use",
    )  # fmt: skip
    ap.add_argument("--out", type=Path, default=REPO / "build/match")
    ap.add_argument("--render", action="store_true", help="also render the finished MP4")
    args = ap.parse_args()

    files = sorted(p for p in args.footage.iterdir() if p.suffix.lower() in VIDEO_SUFFIXES)
    template = json.loads(args.template.read_text("utf-8"))
    public = args.out / "public"
    project, summary = match(template, files, public, MatchConfig.load())
    if args.music is not None:
        info = probe(args.music, MediaLimits.load())
        uri = f"music{args.music.suffix.lower()}"
        if info.kind == "video":
            # the reference Reel itself: keep only its soundtrack, untouched when it is AAC
            if info.audio_codec is None:
                raise SystemExit("--music: that video has no audio track")
            uri = "music.m4a"
            reencode = ["-c:a", "aac", "-b:a", "320k"]
            codec = ["-c:a", "copy"] if info.audio_codec == "aac" else reencode
            extract = ["ffmpeg", "-v", "error", "-y", "-i", str(args.music), "-map", "0:a:0", "-vn",
                       *codec, str(public / uri)]  # fmt: skip
            subprocess.run(extract, check=True, timeout=300)
        else:
            shutil.copyfile(args.music, public / uri)
        project["assets"].append(
            {"id": "music", "kind": "audio", "durationMs": info.duration_ms, "uri": uri}
        )
        project["music"] = {**(project.get("music") or {}), "assetId": "music"}
    validate_project(project)
    (args.out / "project.json").write_text(json.dumps(project, indent=2), encoding="utf-8")
    props = args.out / "props.json"
    props.write_text(json.dumps({"project": project}), encoding="utf-8")
    print(
        f"slots: {summary.good} good, {summary.usable} usable, {summary.missing} left empty; "
        f"{summary.cutouts_waiting} cut-outs waiting for subject matting"
    )
    print(f"project: {args.out / 'project.json'}")
    if args.render:
        video = args.out / "matched.mp4"
        render = [
            "npx", "remotion", "render", "src/index.ts", "Project", str(video.resolve()),
            f"--props={props.resolve()}", f"--public-dir={public.resolve()}", "--crf=14",
            "--log=error",
        ]  # fmt: skip
        subprocess.run(render, cwd=REPO / "services/renderer", check=True, timeout=3600)
        print(f"video: {video}")


if __name__ == "__main__":
    main()
