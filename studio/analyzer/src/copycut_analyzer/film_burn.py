"""Short overexposed film-burn pulses that bridge a cut on live footage."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .build import ms

Colour = tuple[int, int, int]


@dataclass(frozen=True, slots=True)
class Burn:
    start: int
    peak: int
    cut: int
    end: int


def find_burns(colours: list[Colour], cuts: list[int], fps: int, cfg: dict[str, Any]) -> list[Burn]:
    """Find brief bright peaks with warm shoulders above the neighbouring footage."""
    reach = max(2, round(cfg["film_burn_window_ms"] * fps / 1000))
    results: list[Burn] = []
    possible_peaks = sorted({
        frame for cut in cuts
        for frame in range(
            max(reach, cut - reach // 2), min(len(colours) - reach, cut + reach // 2 + 1)
        )
        if colours[frame][0] >= cfg["film_burn_peak"]
    })  # fmt: skip
    for peak in possible_peaks:
        if results and peak < results[-1].end:
            continue
        top = colours[peak][0]
        window = colours[peak - reach : peak + reach + 1]
        if top < max(row[0] for row in window):
            continue
        before, after = window[0], window[-1]
        floor = max(before[0], after[0])
        if top - floor < cfg["film_burn_jump"]:
            continue
        chroma = max(before[2] - before[1], after[2] - after[1])
        if not any(v - u >= chroma + cfg["film_burn_warm_shift"] for _, u, v in window):
            continue

        luma_limit = floor + cfg["film_burn_jump"] / 2
        warmth_limit = chroma + cfg["film_burn_warm_shift"] * 0.75

        def lit(frame: int, luma: float = luma_limit, warmth: float = warmth_limit) -> bool:
            y, u, v = colours[frame]
            return y >= luma or v - u >= warmth

        start, stop = peak, peak + 1
        while start > peak - reach + 1 and lit(start - 1):
            start -= 1
        while stop < peak + reach and lit(stop):
            stop += 1
        if stop - start < 2:
            continue
        cut = peak + 1
        while cut < stop and colours[cut][0] >= top - 8:
            cut += 1
        results.append(Burn(start, peak, cut, stop))
    return results


def compact_cuts(cuts: list[int], burns: list[Burn]) -> list[int]:
    """A warm pulse over two adjoining sources should not consume extra footage slots."""
    covered = {f for burn in burns for f in range(burn.start, burn.end + 1)}
    return sorted({*(f for f in cuts if f not in covered), *(burn.cut for burn in burns)})


def add_burn_layers(template: dict[str, Any], burns: list[Burn], fps: int) -> None:
    for burn in burns:
        start, peak, end = (ms(f, fps) for f in (burn.start, burn.peak, burn.end))
        layer_id = f"film_burn_{burn.start}"
        template["layers"].append({
            "id": layer_id, "type": "shape", "startMs": start, "endMs": end, "zIndex": 8,
            "blend": "screen",
            "fill": {"kind": "gradient", "colors": ["#A32C24", "#F46A39", "#FFF4BA"], "angle": 30},
            "tracks": {"opacity": [
                *([{"tMs": 0, "v": 0.3, "ease": "linear"}] if start < peak else []),
                {"tMs": peak - start, "v": 0.96, "ease": "linear"},
                {"tMs": end - start, "v": 0, "ease": "linear"},
            ]},
        })  # fmt: skip
        template["warnings"].append(
            {
                "code": "UNSUPPORTED_EFFECT",
                "layerId": layer_id,
                "message": "Film burn timing is measured. The light texture is approximate.",
            }
        )
