"""Read the soundtrack's phrasing in project time for footage selection."""

from __future__ import annotations

import subprocess
from bisect import bisect_left
from copy import deepcopy
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from .config import MatchConfig

SAMPLE_RATE = 8000  # bass, voice and percussion at analysis resolution


@dataclass(frozen=True, slots=True)
class Soundtrack:
    loudness_rank: tuple[float, ...]
    accents: tuple[int, ...]
    hop_ms: int

    def activity(self, start: int, end: int) -> float | None:
        if not self.loudness_rank or start >= len(self.loudness_rank) * self.hop_ms:
            return None
        lo, hi = start // self.hop_ms, (end + self.hop_ms - 1) // self.hop_ms
        local = self.loudness_rank[lo:hi]
        return sum(local) / len(local) if local else None


def analyse_samples(samples: NDArray[np.float32], cfg: MatchConfig) -> Soundtrack:
    hop = SAMPLE_RATE * cfg.audio_hop_ms // 1000
    size = (len(samples) // hop) * hop
    if size < 3 * hop:
        return Soundtrack((), (), cfg.audio_hop_ms)
    frames = samples[:size].reshape(-1, hop)
    rms = np.sqrt(np.mean(frames**2, axis=1))
    if float(np.ptp(rms)) <= 1e-4:
        return Soundtrack((), (), cfg.audio_hop_ms)
    # Keep musical phrases visible in the envelope, despite individual kick drum hits.
    count = min(len(rms), max(1, round(cfg.flash_ms / cfg.audio_hop_ms)))
    levels = np.convolve(
        np.pad(rms, (count // 2, (count - 1) // 2), mode="edge"),
        np.ones(count) / count,
        mode="valid",
    )
    ordered = np.sort(levels)
    rank_sum = np.searchsorted(ordered, levels) + np.searchsorted(ordered, levels, side="right")
    rank = rank_sum / (2 * len(levels))
    spectrum = np.log1p(np.abs(np.fft.rfft(frames * np.hanning(hop), axis=1)))
    flux = np.maximum(0.0, np.diff(spectrum, axis=0)).mean(axis=1)
    strong = float(np.quantile(flux, cfg.audio_accent_quantile))
    accents = tuple(
        (i + 1) * cfg.audio_hop_ms
        for i in range(1, len(flux) - 1)
        if flux[i] > max(strong, flux[i - 1]) and flux[i] >= flux[i + 1]
    )
    return Soundtrack(tuple(map(float, rank)), accents, cfg.audio_hop_ms)


def read_soundtrack(path: Path, offset_ms: int, duration_ms: int, cfg: MatchConfig) -> Soundtrack:
    # Decode only the portion that the audience hears. No audio or sample arrays are retained.
    raw = subprocess.run([
        "ffmpeg", "-nostdin", "-v", "error", "-ss", f"{offset_ms / 1000:.3f}", "-i", str(path),
        "-t", f"{duration_ms / 1000:.3f}", "-map", "0:a:0", "-vn", "-ac", "1", "-ar",
        str(SAMPLE_RATE), "-f", "f32le", "-",
    ], check=True, capture_output=True, timeout=120).stdout  # fmt: skip
    return analyse_samples(np.frombuffer(raw, dtype="<f4"), cfg)


@dataclass(frozen=True, slots=True)
class MusicCue:
    activity: float | None
    accents: tuple[int, ...]
    cut_accent: float | None


def _closest(events: tuple[int, ...], time: int) -> int | None:
    if not events:
        return None
    i = bisect_left(events, time)
    a, b = events[max(0, i - 1)], events[min(i, len(events) - 1)]
    return a if time - a <= b - time else b


def music_cue(
    music: dict[str, Any],
    soundtrack: Soundtrack | None,
    start: int,
    end: int,
    pace: str,
    cfg: MatchConfig,
) -> MusicCue:
    beats = tuple(sorted(music.get("beatsMs", [])))
    attacks = soundtrack.accents if soundtrack is not None else ()
    events = attacks or beats
    nearest = _closest(tuple(sorted(set(beats) | set(attacks))), start)
    cut_accent = (
        max(0.0, 1 - abs(start - nearest) / cfg.peak_far_ms) if nearest is not None else None
    )
    accents = tuple(t for t in events if start <= t < end)
    activity = soundtrack.activity(start, end) if soundtrack is not None else None
    if activity is not None:
        # The audio changes the intensity of the slot. The reference still controls its length.
        cadence = cfg.audio_cadence[pace]
        activity = (1 - cfg.audio_activity_share) * cadence + cfg.audio_activity_share * activity
    return MusicCue(activity, accents, cut_accent)


def align_plain_cuts(template: dict[str, Any]) -> dict[str, Any]:
    """Move simple beat-adjacent cuts by up to two frames, before picking source windows."""
    music = template.get("music") or {}
    markers = music.get("beatsMs", [])
    beats = tuple(sorted(markers))
    if not beats:
        return template
    fps = template["meta"]["fps"]
    frame_ms = 1000 / fps
    project = deepcopy(template)
    layers = project["layers"]
    video = sorted(
        (layer for layer in layers if layer.get("type") == "video_region"),
        key=lambda layer: layer["startMs"],
    )
    anchors = {layer.get("cutout", {}).get("continues") for layer in video}
    sections = {section["startMs"] for section in music.get("sections", [])}

    def plain(layer: dict[str, Any]) -> bool:
        keys = layer["geometry"]["keyframes"]
        return (
            layer["slot"]["slotId"] not in anchors
            and layer["slot"].get("source") is None
            and len(keys) == 1
            and tuple(keys[0][k] for k in ("x", "y", "w", "h")) == (0, 0, 1, 1)
            and not any(
                layer.get(k)
                for k in (
                    "cutout",
                    "tracks",
                    "presets",
                    "mask",
                    "matte",
                    "slices",
                    "clip",
                    "blend",
                    "timeMap",
                )
            )
        )

    for left, right in pairwise(video):
        cut = right["startMs"]
        if cut != left["endMs"] or cut in sections or not (plain(left) and plain(right)):
            continue
        if left.get("zIndex", 0) != right.get("zIndex", 0):
            continue
        beat = _closest(beats, cut)
        if beat is None:
            continue
        target = round(round(beat / frame_ms) * frame_ms)
        if not 0 < abs(target - cut) <= 2 * frame_ms:
            continue
        # Protect flash edits and any other layer boundary the cut was authored against.
        if (
            min(
                cut - left["startMs"],
                right["endMs"] - cut,
                target - left["startMs"],
                right["endMs"] - target,
            )
            < 400
        ):
            continue
        lo, hi = sorted((cut, target))
        if any(lo <= t <= hi for t in sections) or any(
            lo <= other["startMs"] <= hi
            or lo <= other["endMs"] <= hi
            or (other["type"] == "video_region" and other["startMs"] < hi and lo < other["endMs"])
            for other in layers
            if other is not left and other is not right
        ):
            continue
        left["endMs"], right["startMs"] = target, target
        beat_index = markers.index(beat)
        if "endBeat" in left:
            left["endBeat"] = beat_index
        right["startBeat"] = beat_index
        for layer in (left, right):
            signature = layer["slot"].get("signature", {})
            if "minContinuousMs" in signature:
                signature["minContinuousMs"] = min(
                    signature["minContinuousMs"], layer["endMs"] - layer["startMs"]
                )
    return project
