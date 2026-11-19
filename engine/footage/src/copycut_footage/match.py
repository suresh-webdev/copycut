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
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path
from typing import Any

from copycut_media import MediaLimits, MediaRejected, probe
from copycut_schema import validate_project
from copycut_schema.migrate import migrate
from copycut_schema.needs import slot_needs

from .assign import Candidate, SlotSpec, assign
from .candidates import Shot, candidate_windows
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
    nearest,
    read_npz,
    slot_refs,
)
from .content import similarity as content_similarity
from .cutout import Sam2Box, fill_cutouts
from .describe import Description, Florence
from .describe import model_dir as florence_dir
from .features import FrameFeat, decode, split_shots
from .fill import FootageAsset, MatchSummary, fill_project
from .fit import in_window, needs_fit, role_fit, sideways, size_fit, subject_crop, subject_fit
from .grade import GradeConfig
from .profile import VERSION as PROFILE_VERSION
from .profile import Profile, digest, get_or_build, prune
from .scoring import (
    beat_fit,
    energy,
    energy_scale,
    pace_fit,
    passes_gate,
    quality_parts,
    score_window,
    slot_pace,
    window_stats,
)

REPO = Path(__file__).resolve().parents[4]
VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".mkv", ".webm"}


def _link_or_copy(source: Path, destination: Path) -> None:
    """Hard link when possible: the footage is read-only here, so no multi-GB copy is needed."""
    destination.unlink(missing_ok=True)
    try:
        os.link(source, destination)
    except OSError:
        shutil.copyfile(source, destination)


def slot_role(template: dict[str, Any], layer: dict[str, Any], cfg: MatchConfig) -> str | None:
    """The slot's own `signature.role`, else "opener" for slots starting in the first
    `[roles] opener_ms` and "closer" for slots ending in the last `closer_ms`."""
    own = layer["slot"].get("signature", {}).get("role")
    if own is not None:
        return str(own)
    if layer["startMs"] < cfg.opener_ms:
        return "opener"
    if layer["endMs"] > template["meta"]["durationMs"] - cfg.closer_ms:
        return "closer"
    return None


def build_candidates(
    template: dict[str, Any],
    shots: list[Shot],
    frames: dict[str, list[FrameFeat]],
    cfg: MatchConfig,
    embeddings: dict[str, FrameEmbs] | None = None,
    refs: Vectors | None = None,
    descriptions: dict[str, list[Description]] | None = None,
    aspects: dict[str, float] | None = None,
) -> tuple[list[SlotSpec], dict[str, list[Candidate]]]:
    """Every scored window for every normal slot (cut-out layers are not matched here). With
    reference vectors and footage embeddings, windows are also scored on how they look; with
    descriptions (and each clip's aspect ratio), on what the slot needs (ADR 0004)."""
    regions = [
        la for la in template["layers"] if la["type"] == "video_region" and "cutout" not in la
    ]
    regions.sort(key=lambda la: la["startMs"])
    width, height = template["meta"]["width"], template["meta"]["height"]
    slots: list[SlotSpec] = []
    out: dict[str, list[Candidate]] = {}
    scale = energy_scale(frames)  # calm vs busy, judged against this footage
    beats = [int(b) for b in (template.get("music") or {}).get("beatsMs") or []]
    for layer in regions:
        slot_id = layer["slot"]["slotId"]
        length = layer["endMs"] - layer["startMs"]
        signature = layer["slot"].get("signature", {})
        needs = slot_needs(template, layer)
        role = slot_role(template, layer, cfg)
        box = layer["geometry"]["keyframes"][0]
        slot_aspect = box["w"] * width / max(box["h"] * height, 1e-6)
        pace = slot_pace(length, cfg)
        slots.append(SlotSpec(slot_id, length, layer["startMs"], cfg.importance[pace]))
        ref = slot_refs(refs, slot_id) if refs is not None else None
        scored: list[Candidate] = []
        for window in candidate_windows(shots, length, cfg.window_step_ms, cfg.handle_ms):
            stats = window_stats(frames[window.asset_id], window.in_ms, window.out_ms)
            if stats is None or not passes_gate(stats, cfg):
                continue  # the gate: blurred, badly exposed or shaky footage is never used
            sim = look = None
            if embeddings is not None:
                embs = embeddings[window.asset_id]
                look = nearest(embs, (window.in_ms + window.out_ms) // 2)  # for variety
                if ref is not None:
                    lo, hi = cfg.cos_low, cfg.cos_high
                    sim = content_similarity(embs, window.in_ms, window.out_ms, ref, lo, hi)
            need = subj = fits_role = fits_size = None
            if descriptions is not None and aspects is not None:
                seen = in_window(descriptions.get(window.asset_id, []), window.in_ms, window.out_ms)
                need = needs_fit(needs, seen, slot_aspect, aspects[window.asset_id], cfg.labels)
                subj = subject_fit(signature.get("subject"), seen, cfg.labels)
                fits_role = role_fit(role, seen, cfg.role_words)
                fits_size = size_fit(
                    signature.get("shotType"), seen, cfg.labels, cfg.size_medium_from,
                    cfg.size_close_from,
                )  # fmt: skip
            sharp, _, steady = quality_parts(stats, cfg)
            fits_pace = pace_fit(pace, energy(scale, stats.motion), sharp, steady)
            on_beat = None
            if pace == "beat":
                on_beat = beat_fit(
                    frames[window.asset_id], window.in_ms, window.out_ms, layer["startMs"], beats,
                    cfg,
                )  # fmt: skip
            score = score_window(
                signature, stats, cfg, sim, need, subj, fits_role, fits_pace, on_beat, fits_size
            )
            scored.append(Candidate(window, score, stats, need, look))
        out[slot_id] = scored
    return slots, out


def _crops(
    template: dict[str, Any],
    picks: dict[str, Candidate | None],
    descriptions: dict[str, list[Description]],
    aspects: dict[str, float],
    cfg: MatchConfig,
) -> dict[str, dict[str, float]]:
    """Each picked slot reframed onto its subject (the kind its edits need, else any)."""
    width, height = template["meta"]["width"], template["meta"]["height"]
    out: dict[str, dict[str, float]] = {}
    for layer in template["layers"]:
        if layer["type"] != "video_region" or "cutout" in layer:
            continue
        pick = picks.get(layer["slot"]["slotId"])
        if pick is None:
            continue
        box = layer["geometry"]["keyframes"][0]
        slot_aspect = box["w"] * width / max(box["h"] * height, 1e-6)
        kind = slot_needs(template, layer).get("subject", {}).get("kind", "any")
        w = pick.window
        seen = in_window(descriptions.get(w.asset_id, []), w.in_ms, w.out_ms)
        crop = subject_crop(
            seen, kind, slot_aspect, aspects[w.asset_id], cfg.labels, cfg.crop_min_shift
        )
        if crop is not None:
            out[layer["slot"]["slotId"]] = crop
    return out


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
        "colour": [models.grade.sample_fps, *small],
        "embed": [cfg.embed_fps, *size, cfg.tile_max_aspect, cfg.max_tiles] if with_embs else None,
        "describe": [cfg.describe_fps, *big, cfg.describe_beams] if with_desc else None,
    }  # fmt: skip

    def build() -> Profile:
        embed = (cfg.embed_fps, *size) if with_embs else None
        describe = [(cfg.describe_fps, *big)] if with_desc else []
        colour_in = (models.grade.sample_fps, *small)
        got = decode(path, cfg.fps, cfg.proxy_width, embed, cfg.hwaccel, [colour_in, *describe])
        embs = None
        if with_embs:
            pics = frames_from_raw(got.rgb, *size, cfg.embed_fps)
            embs = embed_frames(models.siglip(), pics, cfg.tile_max_aspect, cfg.max_tiles)
        descs = None
        if with_desc:
            reader = models.florence()
            pics = frames_from_raw(got.files[1], *big, cfg.describe_fps)
            descs = [reader.describe(t, img) for t, img in pics]
        tiny = frames_from_raw(got.files[0], *small, models.grade.sample_fps)
        colour = [(t, colour_sums(img, models.grade)) for t, img in tiny]
        return Profile(got.frames, got.scenes, embs, descs, colour)

    return get_or_build(store, digest(path), params, build)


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


_WHY = {
    "unlinked": "in the original it shows a subject that is not from any of the template's "
    "shots, so there is nothing of yours to cut out",
    "no_slot": "its shot was left empty",
    "no_subject": "the clip has no clear subject to cut out at that moment",
    "doubled": "another shot on screen already shows a person, so it would look like the same "
    "person twice",
    "bad_matte": "the subject could not be separated cleanly from the background",
}


def drop_unmade_cutouts(project: dict[str, Any], unmade: dict[str, str]) -> int:
    """Cut-outs that were not made leave the project (an empty layer would render as a
    placeholder); the slot they continue says why, in plain words (EDIT_ADAPTED)."""
    layers = {la["id"]: la for la in project["layers"]}
    by_slot = {la["slot"]["slotId"]: la["id"] for la in project["layers"]
               if la["type"] == "video_region" and "cutout" not in la}  # fmt: skip
    for layer_id, why in unmade.items():
        cut = layers[layer_id]
        anchor = by_slot.get(cut["cutout"].get("continues", ""), layer_id)
        project["warnings"].append({
            "code": "EDIT_ADAPTED", "layerId": anchor,
            "message": f"A cut-out was left out here: {_WHY[why]}.",
        })  # fmt: skip
    project["layers"] = [la for la in project["layers"] if la["id"] not in unmade]
    project["warnings"] = [
        w for w in project["warnings"]
        if not (w["code"] == "FOOTAGE_MISSING" and w.get("layerId") in unmade)
    ]  # fmt: skip
    return len(unmade)


def match_profiles(
    template: dict[str, Any],
    clips: list[tuple[FootageAsset, Profile]],
    cfg: MatchConfig,
    refs: Vectors | None = None,
) -> tuple[dict[str, Any], MatchSummary, dict[str, list[Description]]]:
    """Fill the template from the clips' stored profiles alone — no media is read (ADR 0005:
    the phone keeps the videos and sends only each clip's facts and profile). Returns the
    project, its summary and the descriptions by asset (for cut-outs, which need the media)."""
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
        if prof.embeddings is not None:
            embeddings[asset.id] = prof.embeddings
        if prof.descriptions is not None:
            descriptions[asset.id] = prof.descriptions
        aspects[asset.id] = asset.width / asset.height
    if not clips:
        raise ValueError("no clips to match")
    embedded = len(embeddings) == len(clips)  # looks: variety, and similarity when refs exist
    described = len(descriptions) == len(clips)
    slots, candidates = build_candidates(
        template, shots, frames, cfg, embeddings if embedded else None, refs,
        descriptions if described else None, aspects,
    )  # fmt: skip
    picks = assign(slots, candidates, cfg)
    crops = _crops(template, picks, descriptions, aspects, cfg) if described else None
    assets = [asset for asset, _ in clips]
    project, summary = fill_project(template, assets, picks, cfg, crops=crops)
    return project, summary, descriptions if described else {}


def match(
    template: dict[str, Any],
    footage: list[Path],
    public: Path,
    cfg: MatchConfig,
    store: Path,
    refs: Vectors | None = None,
) -> tuple[dict[str, Any], MatchSummary]:
    """The local command's path: probe and profile each file, match, then make the cut-outs."""
    limits = MediaLimits.load()
    public.mkdir(parents=True, exist_ok=True)
    pruned = prune(store, cfg.retention_days)
    if pruned:
        print(f"profiles: {pruned} past retention deleted")
    models = Models(cfg)
    clips: list[tuple[FootageAsset, Profile]] = []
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
            asset_id, info.duration_ms, info.width, info.height, info.fps or 30.0, uri, info.hdr
        )
        clips.append((asset, prof))
        how = "profile reused" if reused else "analysed"
        print(f"{asset_id}: {info.duration_ms / 1000:.1f} s, {how}")
    if not clips:
        raise SystemExit("no usable video files found")
    project, summary, descriptions = match_profiles(template, clips, cfg, refs)
    sam_dir = Path(os.environ.get("COPYCUT_MODELS_DIR") or cfg.models_dir).expanduser() / "sam2"
    if descriptions and (sam_dir / "model.safetensors").is_file():
        made, unmade = fill_cutouts(
            project, public, descriptions, cfg.labels, Sam2Box(sam_dir), cfg.cutout_long_side,
            cfg.matte,
        )  # fmt: skip
        adapted = drop_unmade_cutouts(project, unmade)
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
    project, summary = match(template, files, public, MatchConfig.load(), args.profiles, refs)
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
        f"{summary.cutouts_made} cut-outs made, {summary.cutouts_waiting} not made, "
        f"{summary.adapted} edits adapted to the footage"
    )
    print(f"project: {args.out / 'project.json'}")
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
