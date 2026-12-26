"""Matcher configuration, loaded from match_config.toml (never hard-coded at call sites)."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

from .fit import Labels, RoleWords
from .matte import EdgeFilter, MatteRules


@dataclass(frozen=True, slots=True)
class MatchConfig:
    fps: int
    proxy_width: int
    window_step_ms: int
    handle_ms: int
    min_shot_ms: int
    hwaccel: str
    retention_days: float
    scene_threshold: float
    still_max: float
    slow_max: float
    medium_max: float
    camera_smooth_ms: int
    pan_smooth_ms: int
    static_span: float
    static_max_correction: float
    shake_max: float
    correctable_shake_max: float
    pan_min_speed: float
    pan_direction_share: float
    pan_coherence: float
    blur_good: float
    blur_bad: float
    context_ms: int
    under_exposed: float
    over_exposed: float
    models_dir: str
    embed_fps: float
    embed_height: int
    tile_max_aspect: float
    max_tiles: int
    cos_low: float
    cos_high: float
    describe_fps: float
    describe_height: int
    describe_beams: int
    labels: Labels
    cutout_long_side: int
    cutout_retries: int
    matte: MatteRules
    matte_edge: EdgeFilter
    crop_min_shift: float
    sideways_min_people: int
    sideways_ratio: float
    weight_needs: float
    weight_role: float
    opener_ms: int
    closer_ms: int
    wide_min_margin: float
    reference_wide_min_margin: float
    role_words: RoleWords
    weight_subject: float
    weight_similarity: float
    weight_motion: float
    weight_quality: float
    weight_pace: float
    weight_beat: float
    weight_size: float
    weight_interest: float
    weight_framing: float
    interest_words: RoleWords
    repeat_margin_ms: int
    size_medium_from: float
    size_close_from: float
    hold_ms: int
    flash_ms: int
    peak_near_ms: int
    peak_far_ms: int
    peak_prominence: float
    audio_hop_ms: int
    audio_accent_quantile: float
    audio_activity_share: float
    audio_cadence: dict[str, float]
    penalty_motion_cut: float
    importance: dict[str, float]
    beam_width: int
    top_k: int
    per_asset: int
    shortlist_diversity: float
    penalty_repeat_overlap: float
    penalty_color_jump: float
    penalty_context: float
    penalty_asset_share: float
    penalty_similar_look: float
    look_from: float
    look_full: float
    same_take_similarity: float
    novel_view_score_gap: float
    penalty_relation: float
    scene_similarity: float
    scene_capture_gap: int
    scene_chunk_ms: int
    scene_run_length: int
    scene_limit: int
    penalty_scene_change: float
    penalty_scene_limit: float
    penalty_scene_reverse: float
    subject_edge: float
    face_max_share: float
    visual_margin: float
    caption_share: float
    min_interest: float
    min_framing: float
    obstruction_margin: float
    obstruction_penalty: float
    good: float
    unsuitable_look: float
    look_margin: float
    unjudged_ms: int
    start_share: float
    min_quality: float
    needs_met: float
    cutout_unmade: float

    @classmethod
    def load(cls, path: Path | None = None) -> MatchConfig:
        if path is None:
            ref = resources.files("copycut_footage").joinpath("match_config.toml")
            text = ref.read_text("utf-8")
        else:
            text = path.read_text("utf-8")
        c = tomllib.loads(text)
        weights = c["score_weights"]
        total = float(sum(weights.values()))
        if total <= 0:
            raise ValueError("score_weights must sum to more than zero")
        return cls(
            fps=int(c["sampling"]["fps"]),
            proxy_width=int(c["sampling"]["proxy_width"]),
            window_step_ms=int(c["sampling"]["window_step_ms"]),
            handle_ms=int(c["sampling"]["handle_ms"]),
            min_shot_ms=int(c["sampling"]["min_shot_ms"]),
            hwaccel=str(c["sampling"]["hwaccel"]),
            retention_days=float(c["profile"]["retention_days"]),
            scene_threshold=float(c["shots"]["scene_threshold"]),
            still_max=float(c["motion"]["still_max"]),
            slow_max=float(c["motion"]["slow_max"]),
            medium_max=float(c["motion"]["medium_max"]),
            camera_smooth_ms=int(c["camera"]["shake_smooth_ms"]),
            pan_smooth_ms=int(c["camera"]["pan_smooth_ms"]),
            static_span=float(c["camera"]["static_span"]),
            static_max_correction=float(c["camera"]["static_max_correction"]),
            shake_max=float(c["camera"]["shake_max"]),
            correctable_shake_max=float(c["camera"]["correctable_shake_max"]),
            pan_min_speed=float(c["camera"]["pan_min_speed"]),
            pan_direction_share=float(c["camera"]["pan_direction_share"]),
            pan_coherence=float(c["camera"]["pan_coherence"]),
            blur_good=float(c["quality"]["blur_good"]),
            blur_bad=float(c["quality"]["blur_bad"]),
            context_ms=int(c["quality"]["context_ms"]),
            under_exposed=float(c["quality"]["under_exposed"]),
            over_exposed=float(c["quality"]["over_exposed"]),
            models_dir=str(c["content"]["models_dir"]),
            embed_fps=float(c["content"]["embed_fps"]),
            embed_height=int(c["content"]["embed_height"]),
            tile_max_aspect=float(c["content"]["tile_max_aspect"]),
            max_tiles=int(c["content"]["max_tiles"]),
            cos_low=float(c["content"]["cos_low"]),
            cos_high=float(c["content"]["cos_high"]),
            describe_fps=float(c["describe"]["fps"]),
            describe_height=int(c["describe"]["height"]),
            describe_beams=int(c["describe"]["num_beams"]),
            cutout_long_side=int(c["cutout"]["long_side"]),
            cutout_retries=int(c["cutout"]["retries"]),
            matte=MatteRules(
                min_inside_share=float(c["cutout"]["min_inside_share"]),
                box_margin=float(c["cutout"]["box_margin"]),
                min_box_fill=float(c["cutout"]["min_box_fill"]),
                max_box_fill=float(c["cutout"]["max_box_fill"]),
                stable_share=float(c["cutout"]["stable_share"]),
                max_border_share=float(c["cutout"].get("max_border_share", 0.55)),
                prompts=int(c["cutout"]["prompts"]),
            ),
            matte_edge=EdgeFilter(
                radius=int(c["cutout"]["edge_radius"]), eps=float(c["cutout"]["edge_eps"])
            ),
            crop_min_shift=float(c["crop"]["min_shift"]),
            sideways_min_people=int(c["orientation"]["min_people"]),
            sideways_ratio=float(c["orientation"]["wide_ratio"]),
            labels=Labels(
                person=frozenset(str(x).lower() for x in c["describe"]["labels"]["person"]),
                ignored=frozenset(str(x).lower() for x in c["describe"]["labels"]["ignored"]),
                min_area=float(c["describe"]["labels"]["min_area"]),
                separable_area=float(c["describe"]["labels"]["separable_area"]),
                scenery_max_person=float(c["describe"]["labels"]["scenery_max_person"]),
                subject_scale_min=float(c["describe"]["labels"]["subject_scale_min"]),
                cover_share=float(c["describe"]["labels"]["cover_share"]),
                shape_ratio_max=float(c["describe"]["labels"]["shape_ratio_max"]),
            ),
            weight_needs=float(weights["needs"]) / total,
            weight_role=float(weights["role"]) / total,
            opener_ms=int(c["roles"]["opener_ms"]),
            closer_ms=int(c["roles"]["closer_ms"]),
            wide_min_margin=float(c["roles"]["wide_min_margin"]),
            reference_wide_min_margin=float(c["roles"]["reference_wide_min_margin"]),
            role_words=RoleWords(
                prefer={r: frozenset(c["roles"][f"{r}_prefer"]) for r in ("opener", "closer")},
                avoid={r: frozenset(c["roles"][f"{r}_avoid"]) for r in ("opener", "closer")},
            ),
            weight_subject=float(weights["subject"]) / total,
            weight_similarity=float(weights["similarity"]) / total,
            weight_motion=float(weights["motion"]) / total,
            weight_quality=float(weights["quality"]) / total,
            weight_pace=float(weights["pace"]) / total,
            weight_beat=float(weights["beat"]) / total,
            weight_size=float(weights["shot_size"]) / total,
            weight_interest=float(weights["interest"]) / total,
            weight_framing=float(weights["framing"]) / total,
            interest_words=RoleWords(
                prefer={"any": frozenset(c["interest"]["prefer"])},
                avoid={"any": frozenset(c["interest"]["avoid"])},
            ),
            repeat_margin_ms=int(c["assign"]["repeat_margin_ms"]),
            size_medium_from=float(c["shot_size"]["medium_from"]),
            size_close_from=float(c["shot_size"]["close_from"]),
            hold_ms=int(c["pace"]["hold_ms"]),
            flash_ms=int(c["pace"]["flash_ms"]),
            peak_near_ms=int(c["pace"]["peak_near_ms"]),
            peak_far_ms=int(c["pace"]["peak_far_ms"]),
            peak_prominence=float(c["pace"]["peak_prominence"]),
            audio_hop_ms=int(c["music_match"]["hop_ms"]),
            audio_accent_quantile=float(c["music_match"]["accent_quantile"]),
            audio_activity_share=float(c["music_match"]["activity_share"]),
            audio_cadence={k: float(v) for k, v in c["music_match"]["cadence"].items()},
            penalty_motion_cut=float(c["music_match"]["penalty_motion_cut"]),
            importance={k: float(c["pace"]["importance"][k]) for k in ("hold", "beat", "flash")},
            beam_width=int(c["assign"]["beam_width"]),
            top_k=int(c["assign"]["top_k"]),
            per_asset=int(c["assign"]["per_asset"]),
            shortlist_diversity=float(c["assign"]["shortlist_diversity"]),
            penalty_repeat_overlap=float(c["assign"]["penalty_repeat_overlap"]),
            penalty_color_jump=float(c["assign"]["penalty_color_jump"]),
            penalty_context=float(c["assign"]["penalty_context"]),
            penalty_asset_share=float(c["assign"]["penalty_asset_share"]),
            penalty_similar_look=float(c["assign"]["penalty_similar_look"]),
            look_from=float(c["assign"]["look_from"]),
            look_full=float(c["assign"]["look_full"]),
            same_take_similarity=float(c["assign"].get("same_take_similarity", 0.90)),
            novel_view_score_gap=float(c["assign"].get("novel_view_score_gap", 0.23)),
            penalty_relation=float(c["assign"]["penalty_relation"]),
            scene_similarity=float(c["scenes"]["similarity"]),
            scene_capture_gap=int(c["scenes"]["capture_gap"]),
            scene_chunk_ms=int(c["scenes"]["chunk_ms"]),
            scene_run_length=int(c["scenes"]["run_length"]),
            scene_limit=int(c["scenes"]["section_limit"]),
            penalty_scene_change=float(c["scenes"]["penalty_change"]),
            penalty_scene_limit=float(c["scenes"]["penalty_limit"]),
            penalty_scene_reverse=float(c["scenes"]["penalty_reverse"]),
            subject_edge=float(c["interest"]["subject_edge"]),
            face_max_share=float(c["interest"]["face_max_share"]),
            visual_margin=float(c["interest"]["visual_margin"]),
            caption_share=float(c["interest"]["caption_share"]),
            min_interest=float(c["interest"]["min_interest"]),
            min_framing=float(c["interest"]["min_framing"]),
            obstruction_margin=float(c["interest"]["obstruction_margin"]),
            obstruction_penalty=float(c["interest"]["obstruction_penalty"]),
            good=float(c["outcome"]["good"]),
            unsuitable_look=float(c["outcome"]["unsuitable_look"]),
            look_margin=float(c["outcome"]["look_margin"]),
            unjudged_ms=int(c["outcome"]["unjudged_ms"]),
            start_share=float(c["outcome"]["start_share"]),
            min_quality=float(c["outcome"]["min_quality"]),
            needs_met=float(c["outcome"]["needs_met"]),
            cutout_unmade=float(c["outcome"]["cutout_unmade"]),
        )
