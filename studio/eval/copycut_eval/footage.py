"""Measure shake and cut relations, and score human footage and blind flow picks."""

from __future__ import annotations

import argparse
import io
import json
import random
import subprocess
from bisect import bisect_right
from collections import defaultdict
from importlib import resources
from itertools import pairwise
from pathlib import Path
from statistics import fmean
from typing import Any

import numpy as np

from copycut_footage.assign import shortlist
from copycut_footage.camera import CameraTrack
from copycut_footage.config import MatchConfig
from copycut_footage.content import PictureInterest, Vectors, nearest, read_npz
from copycut_footage.features import FrameFeat, camera_features, smooth_path, split_shots
from copycut_footage.fill import FootageAsset
from copycut_footage.match import profile_candidates
from copycut_footage.profile import Profile, digest, load
from copycut_footage.scoring import (
    activity_at,
    beat_fit,
    energy,
    energy_scale,
    slot_pace,
    window_stats,
)
from copycut_footage.soundtrack import Soundtrack, music_cue, read_soundtrack
from copycut_footage.story import cluster_scenes, reference_cuts
from copycut_schema.stabilization import offset_at

Doc = dict[str, Any]


def regions(project: Doc) -> dict[str, Doc]:
    return {
        la["slot"]["slotId"]: la
        for la in project["layers"]
        if la["type"] == "video_region" and "cutout" not in la
    }


def _covered(a: Doc, b: Doc, iou: float) -> bool:
    if a["assetId"] != b["assetId"]:
        return False
    overlap = max(0, min(a["outMs"], b["outMs"]) - max(a["inMs"], b["inMs"]))
    union = max(a["outMs"], b["outMs"]) - min(a["inMs"], b["inMs"])
    return bool(union > 0 and overlap / union >= iou)


def top3_hit_rate(ranked: dict[str, list[Doc]], truth: dict[str, list[Doc]], iou: float) -> float:
    return fmean(
        any(_covered(a, b, iou) for a in ranked.get(slot, [])[:3] for b in labels)
        for slot, labels in truth.items()
    )


def pair_preference(votes: dict[str, str], answer: dict[str, str]) -> float:
    judged = [
        value == answer[k] for k, value in votes.items() if k in answer and value in ("A", "B")
    ]
    if not judged:
        raise ValueError("no blind pair votes have been entered")
    return fmean(judged)


def _sum(values: list[float], limit: float | None = None) -> Doc:
    return {
        "n": len(values),
        "mean": fmean(values) if values else None,
        **(
            {
                "overLimit": sum(v > limit for v in values),
                "rate": fmean(v > limit for v in values) if values else None,
            }
            if limit is not None
            else {}
        ),
    }


def relation_errors(project: Doc, profiles: dict[str, Profile], refs: Vectors) -> list[float]:
    slots = regions(project)
    errors = []
    for incoming, (outgoing, target) in reference_cuts(list(slots.values()), refs).items():
        a, b = (slots[s]["slot"]["source"] for s in (outgoing, incoming))
        if target is None or a is None or b is None:
            continue
        pa, pb = profiles.get(a["assetId"]), profiles.get(b["assetId"])
        if pa and pb and pa.embeddings and pb.embeddings:
            similarity = float(
                nearest(pa.embeddings, a["outMs"] - 1) @ nearest(pb.embeddings, b["inMs"])
            )
            errors.append(abs(similarity - target))
    return errors


def evaluate(project: Doc, profiles: dict[str, Profile], refs: Vectors, cfg: MatchConfig) -> Doc:
    assets = {a["id"]: a for a in project.get("assets", [])}
    tracks = {
        key: CameraTrack(value.frames, assets[key]["width"] / assets[key]["height"])
        for key, value in profiles.items()
    }
    tracks = {key: track for key, track in tracks.items() if track.available}
    slots = regions(project)
    raw, corrected, with_stabilization = [], [], []
    displaced = 0
    claimed_static = 0
    for layer in slots.values():
        if (layer["slot"].get("signature", {}).get("motion") or {}).get("type") != "static":
            continue
        claimed_static += 1
        source = layer["slot"]["source"]
        if source is None or source["assetId"] not in tracks:
            continue
        camera = tracks[source["assetId"]].window(source["inMs"], source["outMs"])
        raw.append(camera.shake)
        track = source.get("stabilize")
        value = camera.shake
        span = camera.span
        if track:
            offsets = np.array([offset_at(track["keyframes"], float(t)) for t in camera.times])
            path = (camera.path - offsets) * [1, 1 / camera.aspect]
            span = float(np.max(np.ptp(path, axis=0)))
            high = path - smooth_path(path, round(cfg.fps * cfg.camera_smooth_ms / 2000))
            value = float(np.sqrt(np.mean(np.sum(high**2, axis=1)))) * cfg.fps * 100
            with_stabilization.append(value)
        displaced += span > cfg.static_span
        corrected.append(value)
    shots = [
        shot
        for key, profile in profiles.items()
        for shot in split_shots(
            key, profile.scenes, assets[key]["durationMs"], cfg.scene_threshold, cfg.min_shot_ms
        )
    ]
    capture = {key: i for i, key in enumerate(sorted(profiles))}
    scenes = cluster_scenes(
        shots, {key: p.embeddings for key, p in profiles.items() if p.embeddings}, capture, cfg
    )
    montage = [
        scenes.at(src["assetId"], (src["inMs"] + src["outMs"]) // 2)
        for la in sorted(slots.values(), key=lambda la: la["startMs"])
        if la["endMs"] - la["startMs"] < cfg.flash_ms and (src := la["slot"]["source"])
    ]
    pairs = [(a, b) for a, b in pairwise(montage) if a is not None and b is not None]
    sections = sorted(s["startMs"] for s in (project.get("music") or {}).get("sections", []))
    per_section: dict[int, set[int]] = defaultdict(set)
    seen: list[float] = []
    with resources.as_file(
        resources.files("copycut_footage").joinpath("interest_prompts.npz")
    ) as path:
        visual = PictureInterest(path, cfg.visual_margin)
        picture_scores = {
            key: visual.scores(p.embeddings) for key, p in profiles.items() if p.embeddings
        }
    for layer in slots.values():
        source = layer["slot"]["source"]
        if not source:
            continue
        at = (source["inMs"] + source["outMs"]) // 2
        cid = source["assetId"]
        if (scene := scenes.at(cid, at)) is not None:
            per_section[bisect_right(sections, layer["startMs"])].add(scene)
        if scores := picture_scores.get(cid):
            seen.append(min(scores, key=lambda pair: abs(pair[0] - at))[1])
    return {
        "staticSlots": claimed_static,
        "staticRaw": _sum(raw, cfg.shake_max),
        "staticAfterCrop": _sum(corrected, cfg.shake_max),
        "staticStabilized": _sum(with_stabilization, cfg.shake_max),
        "staticOutsideBox": displaced,
        "relationError": _sum(relation_errors(project, profiles, refs)),
        "flashSceneChanges": sum(a != b for a, b in pairs),
        "flashAdjacentPairs": len(pairs),
        "scenesBySection": {section: len(ids) for section, ids in sorted(per_section.items())},
        "pictureInterest": _sum(seen),
    }


def render_shake(project: Doc, path: Path, cfg: MatchConfig) -> Doc:
    """Measure the actual rendered pixels in each stabilized shot's visible region."""
    meta = project["meta"]
    fps = int(meta["fps"])
    width = cfg.proxy_width
    height = max(2, round(width * meta["height"] / meta["width"] / 2) * 2)
    raw = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-threads",
            "2",
            "-i",
            str(path),
            "-an",
            "-vf",
            f"scale={width}:{height}:flags=area,format=gray",
            "-f",
            "rawvideo",
            "-",
        ],
        check=True,
        stdout=subprocess.PIPE,
        timeout=120,
    )
    frames = np.frombuffer(raw.stdout, np.uint8).reshape(-1, height, width)
    measurements: dict[str, float | None] = {}
    stabilized = set()
    for slot, la in regions(project).items():
        src = la["slot"]["source"]
        static = la["slot"].get("signature", {}).get("motion", {}).get("type") == "static"
        if not src or (not static and not src.get("stabilize")):
            continue
        if src.get("stabilize"):
            stabilized.add(slot)
        boxes = la["geometry"]["keyframes"] + (la.get("mask") or {}).get("keyframes", [])
        x0 = max(0, round(max(k["x"] for k in boxes) * width))
        y0 = max(0, round(max(k["y"] for k in boxes) * height))
        x1 = min(width, round(min(k["x"] + k["w"] for k in boxes) * width))
        y1 = min(height, round(min(k["y"] + k["h"] for k in boxes) * height))
        start, end = (round(la[k] * fps / 1000) for k in ("startMs", "endMs"))
        samples = frames[start:end, y0:y1, x0:x1]
        n, h, w = samples.shape
        measurements[slot] = None
        if n < 3 or min(w, h) < 16:
            continue
        stream = io.BytesIO(f"YUV4MPEG2 W{w} H{h}\n".encode())
        stream.seek(0, 2)
        for frame in samples:
            stream.write(b"FRAME\n" + frame.tobytes())
        stream.seek(0)
        stats = camera_features(
            stream,
            [FrameFeat(round(i * 1000 / fps), 0, 0, 0, 0, 0, 0) for i in range(n)],
            [],
            fps,
            cfg.camera_smooth_ms,
        )
        measurements[slot] = fmean((f.shake or 0) ** 2 for f in stats) ** 0.5
    return {
        **_sum([v for v in measurements.values() if v is not None], cfg.shake_max),
        "stabilized": _sum(
            [v for slot, v in measurements.items() if slot in stabilized and v is not None],
            cfg.shake_max,
        ),
        "bySlot": measurements,
    }


def music_metrics(
    project: Doc, profiles: dict[str, Profile], soundtrack: Soundtrack, cfg: MatchConfig
) -> Doc:
    frames = {key: profile.frames for key, profile in profiles.items() if profile.frames}
    scale = energy_scale(frames)
    found = regions(project)
    music = project.get("music") or {}
    dynamics, timing, cuts = [], [], []
    cues = {}
    for slot, layer in found.items():
        start, end = layer["startMs"], layer["endMs"]
        cues[slot] = cue = music_cue(
            music, soundtrack, start, end, slot_pace(end - start, cfg), cfg
        )
        src = layer["slot"]["source"]
        if not src or src["assetId"] not in frames:
            continue
        fr = frames[src["assetId"]]
        stats = window_stats(fr, src["inMs"], src["outMs"])
        if stats and cue.activity is not None:
            dynamics.append(abs(energy(scale, stats.motion) - cue.activity))
        score = beat_fit(fr, src["inMs"], src["outMs"], start, cue.accents, cfg)
        if score is not None:
            timing.append(score)
    for incoming, (outgoing, _) in reference_cuts(list(found.values()), None).items():
        a, b = (found[s]["slot"]["source"] for s in (outgoing, incoming))
        if not a or not b or a["assetId"] not in frames or b["assetId"] not in frames:
            continue
        accent = cues[incoming].cut_accent
        if accent is not None:
            first = activity_at(frames[a["assetId"]], a["outMs"] - 1, scale)
            second = activity_at(frames[b["assetId"]], b["inMs"], scale)
            cuts.append((1 - accent) * abs(first - second))
    return {
        "activityError": _sum(dynamics),
        "accentFit": _sum(timing),
        "quietCutActivityJump": _sum(cuts),
        "detectedAccents": len(soundtrack.accents),
    }


def blind_pairs(project: Doc, old: Path, new: Path, out: Path, count: int = 30) -> None:
    """Generate randomized A/B clips with the two edits shown side by side."""
    cuts = reference_cuts(list(regions(project).values()), None)
    by_slot = regions(project)
    times = sorted({by_slot[slot]["startMs"] for slot in cuts})
    rand = random.Random(2026)  # noqa: S311 — reproducible, blinded evaluation
    out.mkdir(parents=True, exist_ok=True)
    answer = {}
    fit = "scale=270:480:force_original_aspect_ratio=decrease,pad=270:480:(ow-iw)/2:(oh-ih)/2"
    for i, cut in enumerate(sorted(rand.sample(times, min(count, len(times)))), 1):
        take = f"{i:02d}"
        choice = rand.choice(("A", "B"))
        answer[take] = choice
        a, b = (new, old) if choice == "A" else (old, new)
        start = f"{max(0, cut - 350) / 1000:.3f}"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-ss",
                start,
                "-i",
                str(a),
                "-ss",
                start,
                "-i",
                str(b),
                "-t",
                "0.70",
                "-filter_complex",
                f"[0:v]{fit}[a];[1:v]{fit}[b];[a][b]hstack[compare]",
                "-map",
                "[compare]",
                "-map",
                "0:a:0?",
                "-c:v",
                "libx264",
                "-c:a",
                "aac",
                "-pix_fmt",
                "yuv420p",
                str(out / f"pair-{take}.mp4"),
            ],
            check=True,
            timeout=30,
        )
    (out / "answer.json").write_text(json.dumps(answer, indent=2))
    (out / "ballot.json").write_text(json.dumps(dict.fromkeys(answer), indent=2))


def _profiles(project: Doc, media: Path, store: Path) -> dict[str, Profile]:
    profiles = {}
    for asset in project.get("assets", []):
        if asset["kind"] != "video" or asset.get("derivedFrom"):
            continue
        path = media / asset["uri"]
        if path.is_file() and (profile := load(store, digest(path), None)) is not None:
            profiles[asset["id"]] = profile
    return profiles


def _rankings(
    project: Doc,
    profiles: dict[str, Profile],
    refs: Vectors,
    cfg: MatchConfig,
    soundtrack: Soundtrack | None,
) -> dict[str, list[Doc]]:
    clips = [
        (
            FootageAsset(
                a["id"], a["durationMs"], a["width"], a["height"], a.get("fps", 30), a["uri"]
            ),
            profiles[a["id"]],
        )
        for a in project["assets"]
        if a["id"] in profiles
    ]
    _, candidates, _, _ = profile_candidates(project, clips, cfg, refs, soundtrack)
    return {
        slot: [
            {"assetId": c.window.asset_id, "inMs": c.window.in_ms, "outMs": c.window.out_ms}
            for c in shortlist(options, 3, cfg.per_asset, cfg.shortlist_diversity)
        ]
        for slot, options in candidates.items()
    }


def _read(path: Path) -> Doc:
    data: Doc = json.loads(path.read_text())
    return data


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument(
        "--media", type=Path, required=True, help="original clip folder used by the project"
    )
    parser.add_argument("--profiles", type=Path, required=True)
    parser.add_argument("--refs", type=Path, required=True)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--baseline-media", type=Path)
    parser.add_argument("--baseline-render", type=Path)
    parser.add_argument("--render", type=Path)
    parser.add_argument("--soundtrack", type=Path)
    parser.add_argument("--blind-dir", type=Path)
    parser.add_argument("--ballot", type=Path)
    parser.add_argument("--human-picks", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    cfg, refs = MatchConfig.load(), read_npz(args.refs)
    project = _read(args.project)
    profiles = _profiles(project, args.media, args.profiles)
    result = {"current": evaluate(project, profiles, refs, cfg)}
    soundtrack = None
    if args.soundtrack:
        offset = (project.get("music") or {}).get("offsetMs", 0)
        soundtrack = read_soundtrack(args.soundtrack, offset, project["meta"]["durationMs"], cfg)
        result["current"]["music"] = music_metrics(project, profiles, soundtrack, cfg)
    if args.baseline:
        old = _read(args.baseline)
        old_profiles = _profiles(old, args.baseline_media or args.media, args.profiles)
        result["baseline"] = evaluate(old, old_profiles, refs, cfg)
        if soundtrack is not None:
            result["baseline"]["music"] = music_metrics(old, old_profiles, soundtrack, cfg)
        if args.baseline_render:
            result["baseline"]["renderedShake"] = render_shake(old, args.baseline_render, cfg)
    if args.render:
        result["current"]["renderedShake"] = render_shake(project, args.render, cfg)
    if args.blind_dir and args.baseline_render and args.render and not args.ballot:
        blind_pairs(project, args.baseline_render, args.render, args.blind_dir)
    if args.ballot and args.blind_dir:
        votes = _read(args.ballot)
        answer = _read(args.blind_dir / "answer.json")
        result["current"]["blindPreference"] = pair_preference(votes, answer)
        result["current"]["blindPairsRated"] = sum(votes.get(key) in ("A", "B") for key in answer)
    if args.human_picks:
        truth = _read(args.human_picks)
        result["current"]["top3HitRate"] = top3_hit_rate(
            _rankings(project, profiles, refs, cfg, soundtrack), truth, 0.5
        )
    args.out.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
