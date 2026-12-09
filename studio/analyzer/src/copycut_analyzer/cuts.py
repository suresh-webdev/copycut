"""Cuts and regions inside the footage band.

A full cut replaces the whole band; a region pop is a new rectangle of footage covering part of
it (the vertical strips of the Himachal intro). Both are read from how much of the band changed
between consecutive frames, measured only inside the band so layout animation is not mistaken
for a cut (CLAUDE.md §5.1 step 3).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from itertools import groupby, pairwise
from statistics import median
from typing import Any

from .layout import Band


@dataclass(frozen=True, slots=True)
class Pop:
    """A region of columns [x0, x1) that started showing new footage at `frame`."""

    frame: int
    x0: int
    x1: int


def change_fraction(changed_rows: list[bytes], band: list[Band | None]) -> list[float]:
    """Share of the band that changed on each frame (0 where there is no band)."""
    out: list[float] = []
    for rows, b in zip(changed_rows, band, strict=True):
        if b is None or b[1] <= b[0]:
            out.append(0.0)
        else:
            out.append(sum(rows[b[0] : b[1]]) / 255 / (b[1] - b[0]))
    return out


DUPLICATE = 0.002  # a frame changing less than this share is a repeat of the one before
MIN_TWO_FRAME_CUTS = 8  # minimum sustained evidence for a two-frame montage


def _previous(fraction: list[float], i: int) -> int:
    """The frame to compare frame i with: the one before, unless that one only REPEATS its
    predecessor (30 fps footage in a 60 fps file, v5: every other frame is a copy, so the
    change alternates 0 / normal and every normal frame would look like a spike)."""
    if i >= 2 and fraction[i - 1] < DUPLICATE:
        return i - 2
    return i - 1


def full_cuts(fraction: list[float], band: list[Band | None], cfg: dict[str, Any]) -> list[int]:
    """Frames where the whole band shows new footage.

    A cut is a spike: much of the band changes at once and far more than on the frame before.
    Fast motion keeps the share high for several frames, so it does not spike — except when a
    cut follows it, which is caught by the near-total-change rule.
    """
    out: list[int] = []
    for i in range(1, len(fraction)):
        if band[i] is None or band[i - 1] is None:
            continue  # the band appearing or disappearing is a layout event, not a cut
        now, before = fraction[i], fraction[_previous(fraction, i)]
        spike = now >= cfg["cut_fraction"] and now >= cfg["cut_rise"] * before
        total = now >= cfg["total_change"] and now >= cfg["total_rise"] * before
        if spike or total:
            out.append(i)
    hard = set(out)
    return sorted(hard | _two_frame_cadence(fraction, band, hard, cfg))


def _two_frame_cadence(
    fraction: list[float], band: list[Band | None], hard: set[int], cfg: dict[str, Any]
) -> set[int]:
    """Recover a sustained every-other-frame montage obscured by the duplicate guard."""
    total = cfg["total_change"]
    result: set[int] = set()

    def possible(frame: int) -> bool:
        return fraction[frame] >= total and band[frame] is not None and band[frame - 1] is not None

    for first in (1, 2):
        for strong, group in groupby(range(first, len(fraction), 2), key=possible):
            if not strong:
                continue
            frames = list(group)
            if len(frames) < MIN_TWO_FRAME_CUTS:
                continue
            quiet = sum(fraction[frame + 1] < cfg["cut_fraction"] for frame in frames[:-1])
            anchors = sum(frame in hard for frame in frames)
            # Quiet intermediate frames rule out a continuous transition. Independently
            # detected cuts rule out steady motion in a clip with every frame duplicated.
            if quiet * 2 >= len(frames) - 1 and anchors * 3 >= len(frames):
                result.update(frames)
    return result


def recovered_cuts(
    fraction: list[float],
    band: list[Band | None],
    found: list[int],
    alike: Callable[[int, int], float],
    cfg: dict[str, Any],
) -> list[int]:
    """`found` plus the cuts the spike rule cannot see. `alike(a, b)`: correlation of frames a
    and b (coarse luma grid).

    End of a busy run: a whip or burn keeps the whole band changing for several frames and
    stops ON the cut (v20's whips, v25's burns), so the cut does not rise above the frame
    before; it does stand above the frame after, and shows another picture (a negative or a
    light flash ending keeps the picture: |alike| stays high) than the last frame before the
    run (v27's 603: a car crossing the shot ends on the same view).

    Cadence: a montage cutting every `p` frames over fast footage (v18, v28) leaves some cuts
    no larger than the motion around them. Found cuts on one phase, linked while every beat
    between them changes at least `cut_fraction` of the band, are a cadence when most of
    their gaps are exactly `p`; its empty beats are cuts too, unless the picture stayed (v11's
    footage stutters every 3 frames) or a cut sits on the next frame. Where cadences overlap,
    the one with the most found cuts stands alone: the cuts found between v18's beats (the
    next shot's subject arriving early) line up as shorter cadences of 2 and 6 frames."""
    cuts = set(found)

    def framed(i: int) -> bool:
        return band[i] is not None and band[i - 1] is not None

    for i in range(1, len(fraction) - 1):
        after = i + 2 if fraction[i + 1] < DUPLICATE and i + 2 < len(fraction) else i + 1
        if (
            fraction[i] >= cfg["total_change"]
            and fraction[i] >= cfg["run_end_drop"] * fraction[after]
            and framed(i)
            and band[i + 1] is not None
            and not {i - 1, i + 1} & cuts
            and abs(alike(i, i - 1)) < cfg["run_end_likeness"]
        ):
            before = i - 1
            while before > 0 and framed(before) and fraction[before] >= cfg["cut_fraction"]:
                before -= 1
            if alike(i, before) < cfg["run_end_same_shot"]:
                cuts.add(i)
    cuts |= _dip_cuts(fraction, band, cuts, alike, cfg)
    hard = sorted(cuts)
    cadences: list[tuple[int, int, int, int]] = []  # found cuts, period, first cut, last cut
    for period in range(2, cfg["cadence_max_period"] + 1):
        for phase in range(period):
            chain: list[int] = []
            for cut in [*(c for c in hard if c % period == phase), None]:
                if (
                    chain
                    and cut is not None
                    and cut - chain[-1] <= cfg["cadence_max_skip"] * period
                    and all(
                        fraction[beat] >= cfg["cut_fraction"] and framed(beat)
                        for beat in range(chain[-1] + period, cut, period)
                    )
                ):
                    chain.append(cut)
                    continue
                gaps = [b - a for a, b in pairwise(chain)]
                if len(chain) >= cfg["cadence_min_cuts"] and 2 * gaps.count(period) > len(gaps):
                    cadences.append((len(chain), period, chain[0], chain[-1]))
                chain = [] if cut is None else [cut]
    kept: list[tuple[int, int]] = []
    for _, period, first, last in sorted(cadences, reverse=True):
        if not any(a < last and first < b for a, b in kept):
            kept.append((first, last))
            cuts.update(
                beat
                for beat in range(first, last, period)
                if not {beat - 1, beat + 1} & cuts
                and abs(alike(beat, beat - 1)) < cfg["cadence_likeness"]
            )
    return _lead_cuts(fraction, band, cuts, alike, cfg)


def _dip_cuts(
    fraction: list[float],
    band: list[Band | None],
    cuts: set[int],
    alike: Callable[[int, int], float],
    cfg: dict[str, Any],
) -> set[int]:
    """Cuts inside busy footage (v22's 290, v23's 405, v30's 196): the band already changes
    a lot, so the cut does not spike, but the picture breaks on that one frame only: it is
    unlike the frame before while that frame matched its own predecessor, and the new picture
    holds for the next two frames without the old one coming back (a flash goes away again,
    something crossing the shot leaves the same view; a duplicate frame is skipped)."""
    out: set[int] = set()
    for i in range(2, len(fraction) - 3):
        after = i + 2 if fraction[i + 1] < DUPLICATE else i + 1
        holds = (alike(i - 1, i - 2), alike(after, i), alike(after + 1, after))
        if (
            fraction[i] >= cfg["dip_fraction"]
            and all(band[j] is not None for j in range(i - 2, after + 2))
            and not {i - 1, i + 1} & cuts
            and max(abs(alike(i, i - 1)), abs(alike(after, i - 1))) <= cfg["dip_likeness"]
            and min(holds) >= cfg["dip_holds"]
        ):
            out.add(i)
    return out


def _lead_cuts(
    fraction: list[float],
    band: list[Band | None],
    cuts: set[int],
    alike: Callable[[int, int], float],
    cfg: dict[str, Any],
) -> list[int]:
    """Cuts inside a smear that runs on BOTH sides (v24: the next shot's subject slides in over
    the outgoing shot, both backgrounds smeared). The band stays busy before and after, so the
    cut neither spikes nor ends the run; the picture is another one on that frame and holds
    from it on. A streak of unlike frames (the smear at its strongest) holds one cut, its last
    frame, and none when a cut was already found in it (v30's whip at 289).

    The transition itself can spike (the subject arriving early, the smear clearing): a found
    cut where the picture stays, a few frames before or after a cut that changes it with the
    band busy between the two and no other cut that close, is part of that cut and is dropped."""
    unlike = cfg["lead_likeness"]
    for i in range(2, len(fraction) - 1):
        if (
            min(fraction[i - 1 : i + 2]) >= cfg["lead_busy"]
            and band[i - 1] is not None
            and band[i] is not None
            and band[i + 1] is not None
            and abs(alike(i, i - 1)) < unlike
            and alike(i + 1, i) >= cfg["lead_holds"]
        ):
            first = i
            while first > 1 and abs(alike(first - 1, first - 2)) < unlike:
                first -= 1
            if not cuts & set(range(first - 1, i + 2)):
                cuts.add(i)
    extra: set[int] = set()
    for same in cuts:
        near = [c for c in cuts if 0 < abs(c - same) <= cfg["lead_reach"]]
        if len(near) != 1 or abs(near[0] - same) < 2:
            continue  # cuts close on both sides are a montage's beats
        real = near[0]
        if (
            min(fraction[min(same, real) : max(same, real) + 1]) >= cfg["cut_fraction"]
            and alike(same, same - 1) >= cfg["lead_holds"]
            and abs(alike(real, real - 1)) < unlike
        ):
            extra.add(same)
    return sorted(cuts - extra)


def boundaries(edge_cols: list[bytes], frames: range, edge_rows: float) -> list[int]:
    """Columns that are region boundaries over `frames`: an edge on most rows, most of the time."""
    usable = [edge_cols[f] for f in frames if f < len(edge_cols)]
    if not usable:
        return []
    width = len(usable[0])
    typical = [median(row[x] for row in usable) / 255 for x in range(width)]
    out: list[int] = []
    x = 0
    while x < width:
        if typical[x] >= edge_rows:
            run_end = x
            while run_end + 1 < width and typical[run_end + 1] >= edge_rows:
                run_end += 1
            # the gradient is strongest on the two pixels straddling the boundary
            out.append((x + run_end + 1) // 2 + 1)
            x = run_end + 1
        else:
            x += 1
    return out


def _column_run(hot: list[bool], gap: int) -> tuple[int, int] | None:
    """Pure: the widest run of hot columns, bridging gaps of at most `gap` columns."""
    best: tuple[int, int] | None = None
    x, width = 0, len(hot)
    while x < width:
        if not hot[x]:
            x += 1
            continue
        start, end, cold = x, x + 1, 0
        while end < width and cold <= gap:
            cold = 0 if hot[end] else cold + 1
            end += 1
        end -= cold
        if best is None or end - start > best[1] - best[0]:
            best = (start, end)
        x = end + 1
    return best


def region_pops(
    changed_cols: list[bytes],
    band: list[Band | None],
    box_height: int,
    cuts: set[int],
    cfg: dict[str, Any],
) -> list[Pop]:
    """Frames where one rectangle of columns showed new footage while the rest did not.

    Two rules. Still neighbours (Himachal's strips): one run of columns changed while the rest
    of the band stayed still. Moving neighbours (v3's split screen, panels that keep playing):
    one run of columns SPIKED (changed far more than on the frame before, like a cut) while the
    rest changed no more than on the frame before. The second rule also runs on frames taken
    for full cuts: a cut confined to some of the columns is a pop (the caller drops the cut)."""
    pops: list[Pop] = []
    for i, cols in enumerate(changed_cols):
        b = band[i]
        if i == 0 or b is None or band[i - 1] is None:
            continue
        share = (b[1] - b[0]) / box_height
        if share < cfg["min_band_share"]:
            continue
        width = len(cols)
        level = [min(1.0, v / 255 / share) for v in cols]
        pop = None if i in cuts else _still_neighbours(level, cfg)
        if pop is None:
            totals = [sum(c) / 255 / width for c in changed_cols[max(0, i - 2) : i + 1]]
            prev = i - 2 if len(totals) == 3 and totals[1] < DUPLICATE else i - 1
            before = [min(1.0, v / 255 / share) for v in changed_cols[prev]]
            pop = _spiking_columns(level, before, cfg)
        if pop is not None and cfg["min_width"] <= (pop[1] - pop[0]) / width <= cfg["max_width"]:
            pops.append(Pop(i, *pop))
    return pops


def _still_neighbours(level: list[float], cfg: dict[str, Any]) -> tuple[int, int] | None:
    width = len(level)
    hot = [x for x in range(width) if level[x] >= cfg["column_changed"]]
    if not hot:
        return None
    x0, x1 = hot[0], hot[-1] + 1
    outside = [level[x] for x in range(width) if x < x0 or x >= x1]
    quiet = (sum(outside) / len(outside)) if outside else 0.0
    if len(hot) / (x1 - x0) >= 0.7 and quiet <= cfg["outside_quiet"]:
        return x0, x1
    return None


def _spiking_columns(
    level: list[float], before: list[float], cfg: dict[str, Any]
) -> tuple[int, int] | None:
    width = len(level)
    rise = cfg["spike_rise"]
    hot = [level[x] >= cfg["column_changed"] and level[x] >= rise * before[x] for x in range(width)]
    run = _column_run(hot, round(cfg["spike_gap"] * width))
    if run is None:
        return None
    x0, x1 = run
    outside = [x for x in range(width) if x < x0 or x >= x1]
    if not outside:
        return None  # the whole width: a full cut
    now = sum(level[x] for x in outside) / len(outside)
    was = sum(before[x] for x in outside) / len(outside)
    if sum(hot[x0:x1]) / (x1 - x0) >= 0.7 and now <= was * rise / 2 + cfg["outside_quiet"]:
        return x0, x1
    return None


def snap(pop: Pop, lines: list[int], width: int, snap_width: float) -> Pop:
    """Move a pop's sides onto the nearest region boundary (or the frame edge)."""
    reach = snap_width * width
    options = [0, *lines, width]

    def nearest(x: int) -> int:
        best = min(options, key=lambda line: abs(line - x))
        return best if abs(best - x) <= reach else x

    return Pop(pop.frame, nearest(pop.x0), nearest(pop.x1))


def confirm_panel(
    pop: Pop,
    edges: list[bytes],
    window: range,
    width: int,
    cfg: dict[str, Any],
    changed: bytes | None = None,
    band_share: float = 1.0,
) -> Pop | None:
    """Confirm a strip from its persistent seam or the held picture around its onset."""
    lines = boundaries(edges, window, cfg["edge_rows"])
    aligned = snap(pop, lines, width, cfg["snap_width"])
    fraction = (aligned.x1 - aligned.x0) / width
    if not cfg["min_width"] <= fraction <= cfg["max_width"]:
        return None
    # A strip revealed over a held picture can have a low-contrast boundary.
    # In that case the still pixels outside it supply independent evidence.
    if changed and band_share > 0:
        level = [min(1.0, value / (255 * band_share)) for value in changed]
        if _still_neighbours(level, cfg) == (pop.x0, pop.x1):
            return aligned
    if not all(x in (0, width) or x in lines for x in (aligned.x0, aligned.x1)):
        return None
    return aligned
