"""Generate matching candidates and score each continuous window for its slot."""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import replace
from importlib import resources
from statistics import fmean
from typing import Any

from copycut_schema.needs import slot_needs

from .assign import Candidate, SlotSpec, shortlist
from .bins import footage_bin, preferred_bins, window_bin
from .camera import CameraTrack, stabilize
from .candidates import Shot, candidate_windows
from .config import MatchConfig
from .content import FrameEmbs, PictureInterest, PictureScore, Vectors, nearest, slot_refs
from .cutout import subject_lead_ms
from .cutout_context import mask_score, person_mask_fit
from .describe import Description
from .features import FrameFeat
from .fit import (
    detail_in_shot,
    framing_fit,
    in_window,
    needs_fit,
    role_fit,
    size_fit,
    subject_crop,
    subject_fit,
)
from .scoring import (
    activity_at,
    beat_fit,
    context_stats,
    energy,
    energy_scale,
    pace_fit,
    passes_gate,
    quality_parts,
    score_window,
    slot_pace,
    window_stats,
)
from .soundtrack import Soundtrack, music_cue
from .story import cluster_scenes, reference_cuts, section_views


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


def _unturn_clear(box: dict[str, float], turn: int) -> dict[str, float]:
    """Map a keep-clear area back into the fitted source before a clockwise turn."""
    x, y, w, h = (box[k] for k in "xywh")
    if turn == 90:
        return dict(x=y, y=1 - x - w, w=h, h=w)
    if turn == -90:
        return dict(x=1 - y - h, y=x, w=h, h=w)
    return dict(x=1 - x - w, y=1 - y - h, w=w, h=h)


def _picture_sample(scores: list[PictureScore], time: int) -> PictureScore:
    index = bisect_right(scores, time, key=lambda row: row.time_ms)
    before = scores[max(0, index - 1)]
    after = scores[min(len(scores) - 1, index)]
    return before if time - before.time_ms <= after.time_ms - time else after


def build_candidates(
    template: dict[str, Any],
    shots: list[Shot],
    frames: dict[str, list[FrameFeat]],
    cfg: MatchConfig,
    embeddings: dict[str, FrameEmbs] | None = None,
    refs: Vectors | None = None,
    descriptions: dict[str, list[Description]] | None = None,
    aspects: dict[str, float] | None = None,
    sizes: dict[str, tuple[int, int]] | None = None,
    capture: dict[str, int] | None = None,
    soundtrack: Soundtrack | None = None,
) -> tuple[list[SlotSpec], dict[str, list[Candidate]]]:
    """Every scored window for every normal slot (cut-out layers are not matched here). With
    reference vectors and footage embeddings, windows are also scored on how they look; with
    descriptions (and each clip's aspect ratio), on what the slot needs (ADR 0004)."""
    regions = [
        la for la in template["layers"] if la["type"] == "video_region" and "cutout" not in la
    ]
    regions.sort(key=lambda la: la["startMs"])
    width, height = template["meta"]["width"], template["meta"]["height"]
    panels = {
        la["id"]
        for la in regions
        if la.get("mask") or any(k["w"] < 1 or k["h"] < 1 for k in la["geometry"]["keyframes"])
    }
    composed: set[str] = set()
    for i, first in enumerate(regions):
        for second in regions[i + 1 :]:
            if second["startMs"] >= first["endMs"]:
                break
            if first["id"] in panels or second["id"] in panels:
                composed.update((first["id"], second["id"]))
    cuts = reference_cuts(regions, refs)
    sections = sorted(s["startMs"] for s in (template.get("music") or {}).get("sections", []))
    section_refs = section_views(regions, sections, refs)
    tracks = {asset: CameraTrack(data, aspects[asset]) for asset, data in frames.items()
              if aspects and data and data[0].shake is not None}  # fmt: skip
    tracks = {asset: track for asset, track in tracks.items() if track.available}
    scenes = cluster_scenes(shots, embeddings or {}, capture, cfg) if capture else None
    pictures: dict[str, list[PictureScore]] = {}
    picture_model = None
    if embeddings:
        with resources.as_file(
            resources.files(__package__).joinpath("interest_prompts.npz")
        ) as path:
            picture_model = PictureInterest(path, cfg.visual_margin)
            pictures = {
                asset: picture_model.frame_scores(data) for asset, data in embeddings.items()
            }
    bins = {asset: {d.t_ms: footage_bin(d, cfg.labels) for d in data}
            for asset, data in (descriptions or {}).items()}  # fmt: skip
    slots: list[SlotSpec] = []
    out: dict[str, list[Candidate]] = {}
    scale = energy_scale(frames)  # calm vs busy, judged against this footage
    music = template.get("music") or {}
    asset_shots: dict[str, list[Shot]] = {}
    for shot in shots:
        asset_shots.setdefault(shot.asset_id, []).append(shot)
    cutouts = [la for la in template["layers"] if la["type"] == "video_region" and "cutout" in la]
    for layer in regions:
        slot_id = layer["slot"]["slotId"]
        length = layer["endMs"] - layer["startMs"]
        signature = layer["slot"].get("signature", {})
        required_details = frozenset(word.lower() for word in signature.get("requiredDetails", []))
        clean, handles, leads = person_mask_fit(layer, cutouts, template)
        motion = signature.get("motion") or {}
        motion_kind = motion.get("type")
        tracks_motion = motion_kind in ("static", "pan", "tilt")
        needs = slot_needs(template, layer)
        turn = layer["geometry"].get("sourceTurn") or 0
        if turn and needs.get("keepClear"):
            needs["keepClear"] = [_unturn_clear(area, turn) for area in needs["keepClear"]]
        lead = subject_lead_ms(layer, template["meta"].get("fps", 30), cfg.flash_ms)
        if lead and layer["id"] not in composed:
            subject = needs.setdefault("subject", {"kind": "any"})
            subject["separable"] = True
        kind = needs.get("subject", {}).get("kind", "any")
        shot_type = signature.get("shotType")
        person = signature.get("subject") in ("person", "people")
        close_person = person and shot_type in ("close", "extreme_close")
        requires_tight_person = person and shot_type == "extreme_close"
        role = slot_role(template, layer, cfg)
        showcase = layer["startMs"] == 0 or layer["endMs"] == template["meta"]["durationMs"]
        person_showcase = close_person or (
            person and shot_type == "medium" and showcase
            and (layer["startMs"] == 0 or signature.get("role") == "closer")
        )  # fmt: skip
        destination_closer = (
            role == "closer"
            and layer["endMs"] == template["meta"]["durationMs"]
            and layer["id"] not in composed
            and not lead
            and not person_showcase
            and length >= (cfg.flash_ms if signature.get("role") == "closer"
                           and signature.get("shotType") in ("wide", "extreme_wide")
                           else cfg.hold_ms)
        )  # fmt: skip
        wide_showcase = (
            showcase
            and role in ("opener", "closer")
            and signature.get("shotType") in ("wide", "extreme_wide")
            and length >= cfg.flash_ms
        )
        box = max(layer["geometry"]["keyframes"], key=lambda k: k["w"] * k["h"])
        slot_aspect = box["w"] * width / max(box["h"] * height, 1e-6)
        if abs(turn) == 90:
            slot_aspect = 1 / slot_aspect
        pace = slot_pace(length, cfg)
        preferred = preferred_bins(
            signature.get("subject"), signature.get("shotType"), role, layer["id"] in composed, pace
        )
        if destination_closer:
            preferred = frozenset({"place"})
        cue = music_cue(music, soundtrack, layer["startMs"], layer["endMs"], pace, cfg)
        previous, relation = cuts.get(slot_id, (None, None))
        chapter = bisect_right(sections, layer["startMs"])
        chapter_ref = section_refs.get(chapter)
        ref = slot_refs(refs, slot_id) if refs is not None else None
        slots.append(
            SlotSpec(
                slot_id,
                length,
                layer["startMs"],
                cfg.importance[pace],
                chapter,
                previous,
                relation,
                cue.cut_accent,
                panel=layer["id"] in panels,
                reference_look=ref[1] if ref else None,
                same_clip_as=layer["slot"].get("sameClipAs"),
            )
        )
        if (
            wide_showcase
            and not destination_closer
            and picture_model is not None
            and ref is not None
        ):
            reference_picture = picture_model.frame_scores([(0, ref[1])])
            wide_showcase = (
                not reference_picture
                or reference_picture[0].wide_margin >= cfg.reference_wide_min_margin
            )
        scored: list[Candidate] = []
        wide_passing: list[Candidate] = []
        closer_views: list[tuple[float, Candidate]] = []
        person_passing: list[Candidate] = []
        for window in candidate_windows(shots, length, cfg.window_step_ms, cfg.handle_ms):
            asset = window.asset_id
            start, end = window.in_ms, window.out_ms
            middle = (start + end) // 2
            sample_wide = None
            obstructed = False
            scored_frames = pictures.get(asset, [])
            if scored_frames:
                samples = [_picture_sample(scored_frames, t) for t in (start, middle, end - 1)]
                sample_wide = min(row.wide_margin for row in samples)
                if pace != "flash":
                    lo = bisect_right(scored_frames, start, key=lambda row: row.time_ms)
                    hi = bisect_right(scored_frames, end - 1, key=lambda row: row.time_ms)
                    obstructed = any(
                        row.obstruction_margin >= cfg.obstruction_margin
                        for row in (*samples, *scored_frames[lo:hi])
                    )
            track = tracks.get(asset)
            stats = (
                window_stats(frames[asset], start, end)
                if track
                else context_stats(frames[asset], start, end, cfg.context_ms)
            )
            if stats is None:
                continue
            sharp, exposed, steady = quality_parts(stats, cfg)
            if min(sharp, exposed) < cfg.min_quality:
                continue
            if (track is None or not tracks_motion) and not passes_gate(stats, cfg):
                continue
            sim = look = start_look = end_look = None
            embs = (embeddings or {}).get(asset)
            if embs:
                start_look = nearest(embs, start)
                look = nearest(embs, middle)
                end_look = nearest(embs, end - 1)
                if ref is not None:
                    cosine = fmean(
                        float(a @ b) for a, b in zip((start_look, look, end_look), ref, strict=True)
                    )
                    if chapter_ref is not None:
                        share = 0.3 if signature.get("subject") == "scenery" else 0.12
                        cosine = (1 - share) * cosine + share * float(look @ chapter_ref)
                    sim = min(1.0, max(0.0, (cosine - cfg.cos_low) / (cfg.cos_high - cfg.cos_low)))
            need = subj = fits_role = fits_size = interest = framing = crop = None
            seen: list[Description] = []
            aspect = (aspects or {}).get(asset)
            if descriptions is not None and aspects is not None:
                seen = in_window(descriptions.get(asset, []), start, end)
                need = needs_fit(needs, seen, slot_aspect, aspects[asset], cfg.labels)
                subj = subject_fit(signature.get("subject"), seen, cfg.labels)
                fits_role = role_fit(role, seen, cfg.role_words)
                interest = role_fit("any", seen, cfg.interest_words)
                fits_size = size_fit(
                    signature.get("shotType"), seen, cfg.labels, cfg.size_medium_from,
                    cfg.size_close_from, subject=signature.get("subject"),
                )  # fmt: skip
                crop = subject_crop(
                    seen, kind, slot_aspect, aspects[asset], cfg.labels, cfg.crop_min_shift
                )
            if requires_tight_person and fits_size != 1:
                continue  # a group shot cannot replace a designated extreme close-up
            if required_details and not detail_in_shot(
                (descriptions or {}).get(asset, []), window, asset_shots[asset], required_details
            ):
                continue
            if scored_frames:
                visual = fmean(row.interest for row in samples)
                interest = (
                    visual
                    if interest is None
                    else (1 - cfg.caption_share) * visual + cfg.caption_share * interest
                )
            supports_person = False
            if person_showcase:
                if subj is not None:
                    supports_person = subj >= cfg.needs_met and (fits_size or 0) >= cfg.needs_met
                elif scored_frames:
                    supports_person = sum(row.editorial_bin == "people" for row in samples) >= 2
            if (
                interest is not None
                and interest < cfg.min_interest / 2
                and (sim or 0) < 0.5
                and not supports_person
            ):
                continue  # both the content and the slot reference reject this window
            stabilization = mismatch = None
            motion_error = 0.0
            if tracks_motion:
                if track is None:
                    mismatch = "Camera motion could not be verified. "
                else:
                    camera = track.window(start, end)
                    motion_error = camera.shake / cfg.shake_max
                    needs_steady = camera.shake > cfg.shake_max
                    if motion_kind == "static":
                        motion_error += camera.span / cfg.static_span
                        needs_steady |= camera.span > cfg.static_span
                        compatible = camera.span <= cfg.static_max_correction
                    else:
                        compatible = camera.pan(motion, cfg)
                    if (
                        needs_steady
                        and compatible
                        and sizes is not None
                        and camera.shake <= cfg.correctable_shake_max
                    ):
                        stabilization = stabilize(
                            camera,
                            str(motion_kind),
                            crop,
                            layer["geometry"],
                            (width, height),
                            sizes[asset],
                            cfg,
                        )
                    if not compatible or (needs_steady and stabilization is None):
                        mismatch = "Selected one of the steadiest available shots. "
                    elif stabilization is not None:
                        stats = replace(
                            stats, shake=camera.shake * cfg.shake_max / cfg.correctable_shake_max
                        )
                        steady = 1.0 - camera.shake / (2 * cfg.correctable_shake_max)
                if mismatch:
                    seconds = max(1, (length + 999) // 1000)
                    instruction = (
                        "Hold the phone still"
                        if motion_kind == "static"
                        else "Pan smoothly" + (f" {motion['dir']}" if motion.get("dir") else "")
                    )
                    mismatch += f"{instruction} for {seconds} s for a better match."
            if seen and aspect is not None:
                framing = framing_fit(
                    signature.get("shotType"),
                    seen,
                    cfg.labels,
                    cfg.subject_edge,
                    cfg.face_max_share,
                    slot_aspect,
                    aspect,
                    crop,
                    stabilization,
                    start,
                )
                if framing is not None and framing < cfg.min_framing:
                    continue
            fits_pace = pace_fit(pace, energy(scale, stats.motion), sharp, steady, cue.activity)
            on_beat = None
            if cue.accents:
                on_beat = beat_fit(
                    frames[asset], start, end, layer["startMs"], cue.accents,
                    cfg,
                )  # fmt: skip
            score = score_window(
                signature,
                stats,
                cfg,
                sim,
                need,
                subj,
                fits_role,
                fits_pace,
                on_beat,
                fits_size,
                interest,
                framing,
            )
            # Keep low-interest options when independent panels compete.
            if interest is not None and not supports_person:
                score = max(0.0, score - max(0.0, cfg.min_interest - interest) / 3)
            editorial_bin = window_bin(bins[asset][d.t_ms] for d in seen)
            if editorial_bin is None and scored_frames:
                editorial_bin = window_bin(row.editorial_bin for row in samples)
            if editorial_bin in preferred:
                score = min(1.0, score + 0.08)
            elif editorial_bin in ("transit", "texture"):
                score = max(0.0, score - (0.08 if pace == "flash" else 0.18))
            if clean or handles or leads:
                score *= mask_score(
                    window,
                    (descriptions or {}).get(asset, []),
                    asset_shots[asset],
                    (clean, handles, leads),
                    layer,
                    cfg.labels,
                    cfg.cutout_unmade,
                    (width / height, aspects[asset]) if aspects else None,
                )
            if obstructed:
                score = max(0.0, score - cfg.obstruction_penalty)
            if layer["id"] in composed:
                floor = cfg.good - 0.16 if editorial_bin in preferred else cfg.good
                if len(frames) == 1 and score < floor:
                    continue  # sparse coverage cannot fill an independent panel by repeating
                score = max(0.0, score - max(0.0, floor - score) / 2)
            scene = scenes.at(asset, middle) if scenes else None
            candidate = Candidate(
                window,
                score,
                stats,
                needs=need,
                look=look,
                start_look=start_look,
                end_look=end_look,
                scene=scene,
                editorial_bin=editorial_bin,
                crop=crop,
                stabilization=stabilization,
                motion_mismatch=mismatch,
                motion_error=motion_error,
                interest=interest,
                entry_activity=(
                    activity_at(frames[asset], start, scale)
                    if track and (music or soundtrack)
                    else None
                ),
                exit_activity=(
                    activity_at(frames[asset], end - 1, scale)
                    if track and (music or soundtrack)
                    else None
                ),
            )
            scored.append(candidate)
            if supports_person and mismatch is None:
                person_passing.append(candidate)
            if (
                wide_showcase
                and mismatch is None
                and not obstructed
                and sample_wide is not None
                and sample_wide >= cfg.wide_min_margin
            ):
                wide_passing.append(candidate)
                if destination_closer:
                    closer_views.append((sample_wide, candidate))
        if closer_views:
            strongest = max(margin for margin, _ in closer_views)
            wide_passing = [
                c for margin, c in closer_views if strongest - margin <= cfg.visual_margin / 4
            ]
        usable = [c for c in scored if c.motion_mismatch is None]
        if pace != "flash":
            preferred_coverage = any(
                c.editorial_bin in preferred and c.score >= cfg.good for c in usable
            )
            if preferred_coverage:
                usable = [c for c in usable if c.editorial_bin not in ("transit", "texture")]
                wide_passing = [
                    c for c in wide_passing if c.editorial_bin not in ("transit", "texture")
                ]
        destination_views = (
            [c for c in scored if c.editorial_bin == "place" and c.score >= cfg.good - 0.16]
            if destination_closer
            else []
        )
        steady_views = [c for c in destination_views if c.motion_mismatch is None]
        passing = steady_views or destination_views or wide_passing or person_passing or usable
        if layer["id"] in composed or pace == "flash":
            compatible_assets = {candidate.window.asset_id for candidate in passing}
            alternatives = [
                replace(c, score=max(0.0, c.score - 0.12))
                for c in scored
                if c.motion_mismatch
                and c.window.asset_id not in compatible_assets
                and c.editorial_bin in preferred
                and c.score >= cfg.good - 0.16
            ]
            extra = shortlist(alternatives, cfg.top_k, cfg.per_asset, cfg.shortlist_diversity)
            passing = passing + extra
        fallback = sorted(scored, key=lambda c: (c.motion_error, -c.score))
        out[slot_id] = passing or fallback[: cfg.top_k]
    return slots, out
