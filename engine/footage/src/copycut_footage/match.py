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
import os
import re
import shutil
import subprocess
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any

from copycut_media import MediaLimits, MediaRejected, probe
from copycut_schema import validate_project
from copycut_schema.migrate import migrate

from .assign import Candidate, SlotSpec, assign
from .candidates import Shot
from .colour import colour_sums
from .config import MatchConfig
from .content import (
    FrameEmbs,
    Siglip,
    Vectors,
    embed_frames,
    embed_size,
    frames_from_raw,
    model_dir,
    read_npz,
)
from .cutout import Sam2Box, adapt_negative_flashes, fill_cutouts
from .cutout_context import tag_settings
from .describe import Description, Florence
from .describe import model_dir as florence_dir
from .features import FrameFeat, decode, split_shots
from .fill import (
    FootageAsset,
    MatchSummary,
    alike_windows,
    continue_adjacent_shots,
    drop_unmade_cutouts,
    fill_project,
    preroll_warm_flashes,
    refused_at_the_cut,
    telling_reason,
    template_fit,
)
from .fit import sideways
from .grade import GradeConfig, grade_from_profiles
from .profile import VERSION as PROFILE_VERSION
from .profile import Profile, digest, get_or_build, load, prune
from .selection import build_candidates as build_candidates
from .selection import slot_role as slot_role
from .soundtrack import Soundtrack, align_plain_cuts, read_soundtrack

REPO = Path(__file__).resolve().parents[4]
VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".mkv", ".webm"}
_GOPRO = re.compile(r"^G[HXPL](\d{2})(\d{4})$", re.IGNORECASE)


def _link_or_copy(source: Path, destination: Path) -> None:
    """Hard link when possible: the footage is read-only here, so no multi-GB copy is needed."""
    destination.unlink(missing_ok=True)
    try:
        os.link(source, destination)
    except OSError:
        shutil.copyfile(source, destination)


def build_profile(
    path: Path, width: int, height: int, cfg: MatchConfig, store: Path, models: Models
) -> tuple[Profile, bool]:
    """The clip's profile (ADR 0004): stored from an earlier run, else analysed from ONE decode
    (features, a scene score per frame, SigLIP embeddings and Florence-2 descriptions when their
    weights exist) and stored."""
    size = embed_size(width, height, cfg.embed_height)
    big = embed_size(width, height, cfg.describe_height)
    small = (
        models.grade.sample_width,
        max(2, round(models.grade.sample_width * height / width / 2) * 2),
    )
    with_embs, with_desc = models.siglip_ok, models.florence_ok
    params = {
        "version": PROFILE_VERSION, "fps": cfg.fps, "proxy_width": cfg.proxy_width,
        "camera": [cfg.camera_smooth_ms, cfg.scene_threshold],
        "colour": [models.grade.sample_fps, *small],
        "embed": [cfg.embed_fps, *size, cfg.tile_max_aspect, cfg.max_tiles] if with_embs else None,
        "describe": [cfg.describe_fps, *big, cfg.describe_beams] if with_desc else None,
    }  # fmt: skip
    key = digest(path)

    def looks(rgb: bytes) -> FrameEmbs:
        pics = frames_from_raw(rgb, *size, cfg.embed_fps)
        return embed_frames(models.siglip(), pics, cfg.tile_max_aspect, cfg.max_tiles)

    def build() -> Profile:
        embed = (cfg.embed_fps, *size) if with_embs else None
        # Version 5 differs only in the colours of the frames its looks were made from
        # (`features.EXACT_AREA`): keep the rest of it and make the looks again.
        previous = load(store, key, {**params, "version": PROFILE_VERSION - 1})
        if previous is not None:
            if embed is None:
                return previous
            got = decode(path, cfg.fps, cfg.proxy_width, embed, cfg.hwaccel)
            return replace(previous, embeddings=looks(got.rgb))
        describe = [(cfg.describe_fps, *big)] if with_desc else []
        colour_in = (models.grade.sample_fps, *small)
        got = decode(
            path,
            cfg.fps,
            cfg.proxy_width,
            embed,
            cfg.hwaccel,
            [colour_in, *describe],
            camera_smooth_ms=cfg.camera_smooth_ms,
            scene_threshold=cfg.scene_threshold,
        )
        embs = looks(got.rgb) if with_embs else None
        descs = None
        if with_desc:
            reader = models.florence()
            pics = frames_from_raw(got.files[1], *big, cfg.describe_fps)
            descs = [reader.describe(t, img) for t, img in pics]
        tiny = frames_from_raw(got.files[0], *small, models.grade.sample_fps)
        colour = [(t, colour_sums(img, models.grade)) for t, img in tiny]
        return Profile(got.frames, got.scenes, embs, descs, colour)

    return get_or_build(store, key, params, build)


class Models:
    """SigLIP 2 and Florence-2, each loaded only when a profile has to be built: a re-match
    loads no model."""

    def __init__(self, cfg: MatchConfig) -> None:
        self.cfg = cfg
        self.grade = GradeConfig.load()  # colour sums use the grader's own sampling
        self.siglip_dir = model_dir(cfg.models_dir)
        self.florence_dir = florence_dir(cfg.models_dir)
        self.siglip_ok = (self.siglip_dir / "model.safetensors").is_file()
        self.florence_ok = (self.florence_dir / "model.safetensors").is_file()
        self._siglip: Siglip | None = None
        self._florence: Florence | None = None

    def siglip(self) -> Siglip:
        if self._siglip is None:
            self._siglip = Siglip(self.siglip_dir)
        return self._siglip

    def florence(self) -> Florence:
        if self._florence is None:
            self._florence = Florence(self.florence_dir, self.cfg.describe_beams)
        return self._florence


def match_profiles(
    template: dict[str, Any],
    clips: list[tuple[FootageAsset, Profile]],
    cfg: MatchConfig,
    refs: Vectors | None = None,
    soundtrack: Soundtrack | None = None,
    avoid: dict[str, list[tuple[str, int, int]]] | None = None,
) -> tuple[dict[str, Any], MatchSummary, dict[str, list[Description]]]:
    """Fill the template from the clips' stored profiles alone — no media is read (ADR 0005:
    the phone keeps the videos and sends only each clip's facts and profile). Returns the
    project, its summary and the descriptions by asset (for cut-outs, which need the media)."""
    if soundtrack is not None:
        template = align_plain_cuts(template)
    slots, candidates, assets, descriptions = profile_candidates(
        template, clips, cfg, refs, soundtrack
    )
    for slot_id, spans in (avoid or {}).items():  # windows whose cut-out failed at the cut
        candidates[slot_id] = [
            c for c in candidates.get(slot_id, []) if not any(
                c.window.asset_id == asset and c.window.in_ms < out_ms and in_ms < c.window.out_ms
                for asset, in_ms, out_ms in spans)
        ]  # fmt: skip
    alike = alike_windows(candidates, refs, cfg)
    picks = assign(slots, alike, cfg)
    # a shot left empty only because its alike windows clash with other picks gets all its
    # windows back: an unlike clip is reported, an empty shot refuses the whole video
    emptied = {
        s for s, pick in picks.items() if pick is None and len(alike[s]) < len(candidates[s])
    }
    if emptied:
        picks = assign(slots, {s: candidates[s] if s in emptied else alike[s] for s in alike}, cfg)
    project, summary = fill_project(template, assets, picks, cfg, refs=refs)
    if summary.missing or any(
        layer["type"] == "shape" and layer["id"].startswith("warm_flash_")
        for layer in project["layers"]
    ):
        shots = [
            shot
            for asset, profile in clips
            for shot in split_shots(
                asset.id, profile.scenes, asset.duration_ms, cfg.scene_threshold, cfg.min_shot_ms
            )
        ]
        adapted = continue_adjacent_shots(project, shots)
        flashes = preroll_warm_flashes(project, shots)
        summary = replace(
            summary, missing=summary.missing - adapted, adapted=summary.adapted + adapted + flashes
        )
    leads = adapt_negative_flashes(project, descriptions, cfg.labels, cfg.flash_ms)
    project = grade_from_profiles(
        project, {asset.id: profile for asset, profile in clips}, preserve_look=True
    )
    return project, replace(summary, cutouts_waiting=summary.cutouts_waiting + leads), descriptions


def profile_candidates(
    template: dict[str, Any],
    clips: list[tuple[FootageAsset, Profile]],
    cfg: MatchConfig,
    refs: Vectors | None = None,
    soundtrack: Soundtrack | None = None,
) -> tuple[
    list[SlotSpec], dict[str, list[Candidate]], list[FootageAsset], dict[str, list[Description]]
]:
    shots: list[Shot] = []
    frames: dict[str, list[FrameFeat]] = {}
    embeddings: dict[str, FrameEmbs] = {}
    descriptions: dict[str, list[Description]] = {}
    aspects: dict[str, float] = {}
    upright = [
        (asset, prof) for asset, prof in clips
        if not sideways(prof.descriptions or [], cfg.labels, cfg.sideways_min_people,
                        cfg.sideways_ratio)
    ]  # fmt: skip
    if len(upright) < len(clips):
        print(f"{len(clips) - len(upright)} clip(s) skipped (SIDEWAYS)")
    clips = upright or clips  # never leave nothing to match
    for asset, prof in clips:
        frames[asset.id] = prof.frames
        # a scene score for every frame, so no cut is missed
        shots += split_shots(
            asset.id, prof.scenes, asset.duration_ms, cfg.scene_threshold, cfg.min_shot_ms
        )
        if prof.embeddings:
            embeddings[asset.id] = prof.embeddings
        if prof.descriptions is not None:
            descriptions[asset.id] = prof.descriptions
        aspects[asset.id] = asset.width / asset.height
    if not clips:
        raise ValueError("no clips to match")
    dims = Counter(v[0][1].numel() for v in embeddings.values())
    reference_dim = next(iter(refs.values())).numel() if refs else None
    if dims:
        dim = reference_dim or dims.most_common(1)[0][0]
        embeddings = {key: data for key, data in embeddings.items() if data[0][1].numel() == dim}
    capture = {
        asset.id: i
        for i, asset in enumerate(
            sorted(
                (asset for asset, _ in clips),
                key=lambda a: (a.capture_order is None, a.capture_order or 0),
            )
        )
    }
    sizes = {a.id: (a.width, a.height) for a, _ in clips}
    slots, candidates = build_candidates(
        template, shots, frames, cfg, embeddings, refs, descriptions, aspects, sizes, capture,
        soundtrack,
    )  # fmt: skip
    slots, candidates = tag_settings(template, slots, candidates, descriptions)
    return slots, candidates, [asset for asset, _ in clips], descriptions


def match(
    template: dict[str, Any],
    footage: list[Path],
    public: Path,
    cfg: MatchConfig,
    store: Path,
    refs: Vectors | None = None,
    soundtrack: Soundtrack | None = None,
) -> tuple[dict[str, Any], MatchSummary]:
    """The local command's path: probe and profile each file, match, then make the cut-outs."""
    limits = MediaLimits.load()
    public.mkdir(parents=True, exist_ok=True)
    pruned = prune(store, cfg.retention_days)
    if pruned:
        print(f"profiles: {pruned} past retention deleted")
    models = Models(cfg)
    clips: list[tuple[FootageAsset, Profile]] = []

    def order_key(path: Path) -> str:
        match = _GOPRO.fullmatch(path.stem)
        return f"gopro{match[2]}{match[1]}" if match else path.stem.lower()

    ranks = {path: i for i, path in enumerate(sorted(footage, key=order_key))}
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
        _link_or_copy(path, public / uri)
        try:
            prof, reused = build_profile(path, info.width, info.height, cfg, store, models)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            print(f"{asset_id}: skipped (DECODE_FAILED)")  # one bad clip never stops the match
            (public / uri).unlink(missing_ok=True)
            continue
        asset = FootageAsset(
            asset_id,
            info.duration_ms,
            info.width,
            info.height,
            info.fps or 30.0,
            uri,
            info.hdr,
            ranks[path],
        )
        clips.append((asset, prof))
        how = "profile reused" if reused else "analysed"
        print(f"{asset_id}: {info.duration_ms / 1000:.1f} s, {how}")
    if not clips:
        raise SystemExit("no usable video files found")
    sam_dir = Path(os.environ.get("COPYCUT_MODELS_DIR") or cfg.models_dir).expanduser() / "sam2"
    sam = Sam2Box(sam_dir) if (sam_dir / "model.safetensors").is_file() else None
    describe = models.florence().describe if models.florence_ok and sam else None
    avoid: dict[str, list[tuple[str, int, int]]] = {}
    written: set[str] = set()
    best: tuple[int, dict[str, Any], MatchSummary, dict[str, str]] | None = None
    reasons: dict[str, set[str]] = {}  # every reason a cut-out was refused, over all attempts
    for attempt in range(cfg.cutout_retries + 1):
        project, summary, descriptions = match_profiles(
            template, clips, cfg, refs, soundtrack, avoid
        )
        if not (summary.cutouts_waiting and descriptions and sam):
            return project, summary
        made, unmade = fill_cutouts(
            project, public, descriptions, cfg.labels, sam, cfg.cutout_long_side, cfg.matte,
            describe, written,
        )  # fmt: skip
        for layer_id, why in unmade.items():
            reasons.setdefault(layer_id, set()).add(why)
        if best is None or made > best[0]:
            best = (made, project, summary, unmade)
        refused = refused_at_the_cut(project, unmade)
        if not refused or attempt == cfg.cutout_retries:
            break
        for slot_id, span in refused.items():
            avoid.setdefault(slot_id, []).append(span)
        print(f"cut-outs: {len(refused)} refused at the cut; picking their shots again")
    assert best is not None  # noqa: S101 - the loop runs at least once with a SAM model
    made, project, summary, unmade = best
    # say the most telling reason any attempt found: a person big enough but beside the title
    # says more than "too small" from the attempt that was kept
    unmade = {k: telling_reason(reasons.get(k, set()), v) for k, v in unmade.items()}
    used = {a.get("uri") for a in project["assets"]}
    for stale in written - used:  # mattes of attempts not kept
        (public / stale).unlink(missing_ok=True)
    adapted = drop_unmade_cutouts(project, unmade)
    if made:
        project = grade_from_profiles(
            project, {asset.id: profile for asset, profile in clips}, preserve_look=True
        )
    summary = replace(
        summary, cutouts_waiting=0, cutouts_made=made, adapted=summary.adapted + adapted
    )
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
    ap.add_argument("--config", type=Path, help="matcher configuration TOML for this run")
    ap.add_argument(
        "--embeddings", type=Path, default=None,
        help="the template's reference embeddings (make embeddings); default "
        "build/embeddings/<template name>.npz when it exists, else no content matching",
    )  # fmt: skip
    ap.add_argument(
        "--profiles", type=Path, default=REPO / "build/profiles",
        help="footage profile store (analysed once per clip, deleted after the retention window)",
    )  # fmt: skip
    ap.add_argument("--render", action="store_true", help="also render the finished MP4")
    args = ap.parse_args()

    files = sorted(p for p in args.footage.iterdir() if p.suffix.lower() in VIDEO_SUFFIXES)
    template = migrate(json.loads(args.template.read_text("utf-8")))  # 1.1: edits as presets
    public = args.out / "public"
    emb_path = args.embeddings or REPO / "build/embeddings" / f"{args.template.stem}.npz"
    refs = read_npz(emb_path) if emb_path.is_file() else None
    print("content matching: " + ("on" if refs is not None else "off (no reference embeddings)"))
    cfg = MatchConfig.load(args.config)
    info = probe(args.music, MediaLimits.load()) if args.music is not None else None
    soundtrack = None
    if info is not None and args.music is not None:
        if info.audio_codec is None:
            raise SystemExit("--music: that file has no audio track")
        offset = (template.get("music") or {}).get("offsetMs", 0)
        soundtrack = read_soundtrack(args.music, offset, template["meta"]["durationMs"], cfg)
    project, summary = match(template, files, public, cfg, args.profiles, refs, soundtrack)
    if info is not None and args.music is not None:
        uri = f"music{args.music.suffix.lower()}"
        if info.kind == "video":
            # the reference Reel itself: keep only its soundtrack, untouched when it is AAC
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
        f"{summary.cutouts_made} cut-outs made, {summary.cutouts_waiting} not made, "
        f"{summary.adapted} edits adapted to the footage"
    )
    print(f"project: {args.out / 'project.json'}")
    fit = template_fit(project, cfg)
    print(
        f"template fit: {fit['percent']}% "
        f"({fit['suitable']} of {fit['shots']} shots have suitable footage)"
    )
    if not fit["ok"]:
        message = "\n".join(
            [
                f"Not enough suitable videos for this template (needs {fit['needPercent']}%). "
                "Please upload more videos:",
                *(
                    f"  - at {shot['atMs'] / 1000:.1f} s: {shot['text']}, "
                    f"{shot['lengthMs'] / 1000:.1f} s"
                    for shot in fit["missing"]
                ),
            ]
        )
        if args.render:
            raise SystemExit(message)
        print(message)
    if args.render:
        video = args.out / "matched.mp4"
        render = [
            "npx", "remotion", "render", "src/index.ts", "Project", str(video.resolve()),
            f"--props={props.resolve()}", f"--public-dir={public.resolve()}", "--crf=14",
            "--log=error",
        ]  # fmt: skip
        subprocess.run(render, cwd=REPO / "engine/renderer", check=True, timeout=3600)
        print(f"video: {video}")


if __name__ == "__main__":
    main()
