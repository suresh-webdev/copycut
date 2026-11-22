"""Cut-outs: a matted subject layered over other clips (CLAUDE.md §5.1, schema `cutout`).

In this family a cut-out never leaves the footage band. It shows up as a PARTIAL change: one
area of the band changes abruptly while the rest stays still (an "event"), which a normal cut
or region pop never does. Each event is explained by one of two models; the one that fits wins:

- **Hold-over**: the event is where a held subject finally goes. Walking back over earlier
  boundaries (cuts, region pops) that covered the subject's area, the area did NOT change
  while the rest of the boundary did: the subject stayed in front of the new footage. The layer
  starts at the first boundary or event inside the clip it came from (from there on other
  footage is drawn over that clip) and continues that clip's slot, unless the subject's area
  already jumped at that start (other footage than the clip: no `continues`).
  If the subject turns pure white at the event, a white silhouette layer follows; its opacity
  is fitted from the area's brightness against the plate it fades to.
- **Pre-roll**: nothing held it, so the subject arrives early, over the outgoing clip, until
  the next cut. It continues the incoming clip when its area changes clearly less at that cut
  than the rest of the band (the same footage carries on).

Regions and boundaries come from the template already built (analysis by synthesis), measured
on a small proxy of the footage box. Masks: cutout_mattes.py (SAM 2.1).

What the subject IS cannot be measured without a classifier: a matte spanning the band's bottom
edge is `foreground`, anything else is reported as `object` with a LOW_CONFIDENCE warning.
"""

from __future__ import annotations

import os
import subprocess
import time
import tomllib
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any

import torch
import torch.nn.functional as F

from copycut_media import MediaLimits

from . import title_mattes
from .build import ms
from .cutout_layout import Region as Region
from .cutout_layout import frame_number as _frame
from .cutout_layout import grid_cells
from .cutout_layout import regions_of as regions_of
from .cutout_mattes import Sam2Video, segment, write_matte
from .ingest import ingest
from .title_occlusion import TitleSeed

TIMEOUT_S = 600
MATTE_NAME = "cutout_mattes.mkv"  # next to template.json; read by the eval


@dataclass(frozen=True, slots=True)
class Fade:
    """White silhouette opacity: 1 up to `hold_end` (inclusive), linear to 0 at `zero`."""

    hold_end: int
    zero: int


@dataclass(frozen=True, slots=True)
class Cutout:
    start: int
    end: int
    seed: torch.Tensor  # bool (H, W) on the proxy: the event's area
    seed_frame: int  # a frame showing the subject in its own colours
    continues: str | None  # slotId
    subject: str
    flash: Fade | None  # a white silhouette follows from `end` to `flash.zero`
    min_z: int = 0


def load_config() -> dict[str, Any]:
    text = resources.files("copycut_analyzer").joinpath("analyzer_config.toml").read_text("utf-8")
    c = tomllib.loads(text)
    cfg: dict[str, Any] = dict(c["cutouts"])
    root = os.environ.get("COPYCUT_MODELS_DIR") or c["models"]["dir"]
    cfg["model_dir"] = str(Path(root).expanduser() / "sam2")
    return cfg


def change_maps(frames: torch.Tensor) -> torch.Tensor:
    """(T, H, W) largest colour-channel difference to the previous frame (frame 0: none)."""
    f = frames.to(torch.int16)
    diff = (f[1:] - f[:-1]).abs().amax(-1).to(torch.float32)
    return torch.cat([torch.zeros_like(diff[:1]), diff])


def _open(mask: torch.Tensor) -> torch.Tensor:
    """Morphological opening (3x3): drops speckle, keeps areas."""
    m = mask.to(torch.float32)[None, None]
    m = F.max_pool2d(-F.max_pool2d(-m, 3, 1, 1), 3, 1, 1)
    return m[0, 0] > 0.5


def _share(mask: torch.Tensor, within: torch.Tensor) -> float:
    n = int(within.sum())
    return float((mask & within).sum()) / n if n else 0.0


def _layout_change(area: torch.Tensor, footprints: list[torch.Tensor], min_coverage: float) -> bool:
    """Independent panels change nearly edge to edge while neighbouring footage stays."""
    filled = [box for box in footprints if _share(area, box) >= min_coverage]
    return bool(filled) and _share(torch.stack(filled).any(0), area) >= min_coverage


def _localized(area: torch.Tensor, cfg: dict[str, Any]) -> bool:
    """An unlinked subject should have a localized silhouette, with space for a plate."""
    ys, xs = area.nonzero(as_tuple=True)
    box = area[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]
    shorter_extent = min(box.shape[0] / area.shape[0], box.shape[1] / area.shape[1])
    return shorter_extent <= float(cfg["unlinked_max_extent"]) and float(
        box.float().mean()
    ) >= float(cfg["unlinked_min_fill"])


def _is_open(regions: list[Region], f: int) -> bool:
    """Footage on screen at f and every visible region fully open (no band animation)."""
    active = [r for r in regions if r.start <= f < r.end]
    return bool(active) and all(f not in r.closed for r in active)


def events(
    diff: torch.Tensor, regions: list[Region], cfg: dict[str, Any]
) -> dict[int, torch.Tensor]:
    """Frame → area of a partial change: not a region start, the layout still, a share of the
    band changes that was quiet on the frame before."""
    starts = {r.start for r in regions}
    changed = diff > cfg["pixel_change"]
    found: dict[int, torch.Tensor] = {}
    _, height, width = diff.shape
    panels = [(r, r.footprint(height, width)) for r in regions if r.is_panel()]
    grids = {r.grid for r in regions if r.grid is not None}
    cells = [grid_cells(height, width, *grid) for grid in grids]
    for f in range(1, diff.shape[0]):
        if f in starts or not (_is_open(regions, f) and _is_open(regions, f - 1)):
            continue
        new = changed[f] & ~changed[f - 1]
        share = float(new.float().mean())
        before = float(changed[f - 1].float().mean())
        if cfg["event_min_share"] <= share <= cfg["event_max_share"] and share >= cfg[
            "event_rise"
        ] * max(before, 1e-6):
            area = _open(changed[f])
            if not area.any():
                continue
            nearby = [box for r, box in panels if r.start - 1 <= f <= r.end + 1]
            layouts = [nearby, *cells]
            if not any(_layout_change(area, boxes, cfg["layout_fill_share"]) for boxes in layouts):
                found[f] = area
    return found


def _luma(frame: torch.Tensor) -> torch.Tensor:
    f = frame.to(torch.float32)
    return 0.299 * f[..., 0] + 0.587 * f[..., 1] + 0.114 * f[..., 2]


def white_fade(
    frames: torch.Tensor, diff: torch.Tensor, area: torch.Tensor, at: int, cfg: dict[str, Any]
) -> Fade | None:
    """A white silhouette starting at `at`: its opacity from the area's mean brightness, between
    the white frame and the first still frame after it fades (the plate)."""
    px = frames[at][area].to(torch.float32)
    if px.numel() == 0:
        return None
    luma = _luma(frames[at])[area]
    spread = float((px.amax(-1) - px.amin(-1)).mean())
    if float(luma.median()) < cfg["white_luma"] or spread > cfg["white_chroma"]:
        return None
    changed = diff > cfg["pixel_change"]
    fading, plate = False, None
    for f in range(at + 1, min(at + cfg["flash_max_frames"], diff.shape[0])):
        if _share(changed[f], area) >= cfg["fade_change_share"]:
            fading = True
        elif fading:
            plate = f
            break
    if plate is None:
        return None
    white, base = float(luma.mean()), float(_luma(frames[plate])[area].mean())
    alpha = [
        (float(_luma(frames[f])[area].mean()) - base) / (white - base) for f in range(at, plate)
    ]
    hold = 0
    while hold + 1 < len(alpha) and alpha[hold + 1] >= 1 - cfg["opacity_tolerance"]:
        hold += 1
    zero = next(
        (i for i in range(hold + 1, len(alpha)) if alpha[i] <= cfg["opacity_tolerance"]),
        len(alpha),
    )
    return Fade(hold_end=at + hold, zero=at + zero)


def subject_of(area: torch.Tensor, cfg: dict[str, Any]) -> str:
    """`foreground` when the area spans the band's bottom edge; otherwise unknown (`object`)."""
    rows = max(1, round(area.shape[0] * cfg["foreground_rows"]))
    bottom = area[-rows:].float().mean()
    return "foreground" if float(bottom) >= cfg["foreground_bottom_share"] else "object"


def _held_at(
    area: torch.Tensor, e: int, boundaries: list[tuple[int, torch.Tensor]], stayed: torch.Tensor,
    cfg: dict[str, Any],
) -> list[int]:  # fmt: skip
    """Boundaries before `e` that covered `area` while it stayed (walking back until one that
    covered it changed it)."""
    holds = []
    for b, footprint in reversed([bc for bc in boundaries if bc[0] < e]):
        overlap = area & footprint
        if _share(overlap, area) < cfg["hold_min_overlap"]:
            continue  # this boundary did not cover the subject
        if _share(~stayed[b], footprint & ~area) < cfg["event_min_share"]:
            continue  # a hold needs an actual change behind the subject
        if _share(stayed[b], overlap) < cfg["hold_stay_share"]:
            break  # the subject's area changed here: it was not held across
        holds.append(b)
    return holds


def _holds_ending_at_cuts(
    frames: torch.Tensor, diff: torch.Tensor, regions: list[Region], cfg: dict[str, Any]
) -> list[Cutout]:
    """Recover short hold-overs whose removal was classified as a new full-band region."""
    width = frames.shape[2]
    starts: dict[int, Region] = {}
    ends: dict[int, Region] = {}
    visible = torch.zeros(len(frames), dtype=torch.int16)
    for region in regions:
        visible[region.start : region.end] += 1
        if (
            region.x0 == 0 and region.x1 == width and not region.is_panel()
            and not region.shaped and region.grid is None and not region.closed
        ):  # fmt: skip
            starts[region.start] = region
            ends[region.end] = region
    threshold = cfg["stay_change"]
    found = []
    for end in starts:
        plate = ends.get(end)
        if plate is None or not 1 < end < len(frames) - 1:
            continue
        start = plate.start
        parent = ends.get(start)
        if parent is None or not 1 < end - start <= cfg["boundary_hold_max_frames"]:
            continue
        if not bool((visible[start - 1 : end + 1] == 1).all()):
            continue
        area = _open(diff[end] > threshold)
        if not cfg["event_min_share"] <= float(area.float().mean()) <= cfg["event_max_share"]:
            continue
        surrounding_change = _share(diff[end] > threshold, ~area)
        if not _localized(area, cfg) or surrounding_change >= cfg["event_min_share"]:
            continue
        if _share(diff[start] > threshold, ~area) < cfg["event_max_share"]:
            continue
        held = (frames[end - 1].to(torch.int16) - frames[start - 1].to(torch.int16)).abs().amax(-1)
        stay = min(_share(diff[start] < threshold, area), _share(held < threshold, area))
        if stay >= cfg["hold_stay_share"]:
            found.append(
                Cutout(start, end, area, end - 1, parent.slot_id, subject_of(area, cfg), None)
            )
    return found


def detect(frames: torch.Tensor, regions: list[Region], cfg: dict[str, Any]) -> list[Cutout]:
    """Cut-outs on the proxy frames (T, H, W, 3), given the template's regions. Hold-overs are
    resolved first: they claim the events at their start and during their white fade, which
    would otherwise read as pre-rolls."""
    diff = change_maps(frames)
    changed, stayed = diff > cfg["pixel_change"], diff < cfg["stay_change"]
    height, width = frames.shape[1:3]
    found = events(diff, regions, cfg)
    footprints = {r: r.footprint(height, width) for r in regions}
    changes: dict[int, torch.Tensor] = {}
    for r, box in footprints.items():
        if r.start > 0:
            changes[r.start] = changes[r.start] | box if r.start in changes else box
    boundaries = sorted(changes.items())
    marks = sorted({b for b, _ in boundaries} | set(found))
    used: set[int] = set()
    out: list[Cutout] = []
    for e, area in sorted(found.items()):
        holds = [] if e in used else _held_at(area, e, boundaries, stayed, cfg)
        if not holds:
            continue
        first = min(holds)
        parent = max(
            (
                r
                for r, box in footprints.items()
                if r.start < first <= r.end and _share(box, area) >= cfg["hold_min_overlap"]
            ),
            key=lambda r: (r.z, r.start),
            default=None,
        )
        if parent is None:
            continue
        start = next(m for m in marks if parent.start < m <= first)
        new_footage = _share(changed[start], area) >= cfg["continue_change_max"]
        flash = white_fade(frames, diff, area, e, cfg)
        used.update(m for m in found if start <= m <= (flash.zero if flash else e))
        out.append(
            Cutout(
                start=start, end=e, seed=area, seed_frame=e - 1,
                continues=None if new_footage else parent.slot_id,
                subject=subject_of(area, cfg), flash=flash,
            )
        )  # fmt: skip
    cuts = sorted(
        (r for r in regions if r.x0 == 0 and r.x1 == width and not r.is_panel() and r.grid is None),
        key=lambda r: r.start,
    )
    for e, area in sorted(found.items()):
        cut = next((r for r in cuts if r.start > e), None)
        if e in used or cut is None or cut.start - e > cfg["preroll_max_frames"]:
            continue
        inside = _share(diff[cut.start] > cfg["stay_change"], area)
        outside = _share(diff[cut.start] > cfg["stay_change"], ~area)
        if outside < cfg["event_min_share"]:
            continue  # a timeline boundary without a visible plate change is not a reveal
        same = inside <= cfg["preroll_continue_ratio"] * outside
        if not same and not _localized(area, cfg):
            continue
        out.append(
            Cutout(
                start=e, end=cut.start, seed=area, seed_frame=e,
                continues=cut.slot_id if same else None, subject=subject_of(area, cfg), flash=None,
            )
        )  # fmt: skip
    for hold in _holds_ending_at_cuts(frames, diff, regions, cfg):
        if not any(c.start < hold.end and hold.start < c.end for c in out):
            out.append(hold)
    return sorted(out, key=lambda c: c.start)


def cutout_layers(
    cutouts: list[Cutout], regions: list[Region], rect: dict[str, float], fps: int, first_slot: int
) -> list[dict[str, Any]]:
    """Layer JSON for each cut-out (and its white silhouette), numbered from `first_slot`."""
    layers: list[dict[str, Any]] = []

    def add(start: int, end: int, c: Cutout, flash: Fade | None) -> None:
        number = first_slot + len(layers)
        z = max(
            c.min_z, 1 + max((r.z for r in regions if r.start < end and start < r.end), default=0)
        )
        length = ms(end, fps) - ms(start, fps)
        keys: list[dict[str, Any]] = [{"tMs": 0, **rect, "ease": "hold"}]
        if flash is not None:
            hold = ms(flash.hold_end, fps) - ms(start, fps)
            keys = [{"tMs": 0, **rect, "opacity": 1, "ease": "linear"}]
            if 0 < hold < length:
                keys.append({"tMs": hold, **rect, "opacity": 1, "ease": "linear"})
            keys.append({"tMs": length, **rect, "opacity": 0, "ease": "linear"})
        slot_id = f"shot_{number:03d}"
        cutout: dict[str, Any] = {"subject": c.subject}
        if c.continues is not None:
            cutout["continues"] = c.continues
        layers.append(
            {
                "id": f"cutout_{number:03d}", "type": "video_region",
                "startMs": ms(start, fps), "endMs": ms(end, fps), "zIndex": z,
                "geometry": {"keyframes": keys, "fit": "cover"},
                "slot": {
                    "slotId": slot_id,
                    "signature": {
                        "refFrames": [f"emb:ref/{slot_id}_{p}" for p in ("start", "mid", "end")],
                        "minContinuousMs": length, "pose": None,
                    },
                    "source": None,
                },
                "effects": [], "cutout": cutout,
                **({"presets": [{"name": "silhouette_white", "fromMs": 0, "toMs": length}]}
                   if flash is not None else {}),
            }
        )  # fmt: skip

    for c in cutouts:
        add(c.start, c.end, c, None)
        if c.flash is not None and c.flash.zero > c.end:
            add(c.end, c.flash.zero, c, c.flash)
    return layers


def decode(
    src: Path, crop: str, width: int, height: int, first: int = 0, last: int = -1
) -> torch.Tensor:
    """(T, H, W, 3) uint8 frames of the cropped, scaled reference (or of frames first..last)."""
    vf = f"{crop},scale={width}:{height}:flags=area"
    if last >= 0:
        vf = f"select=between(n\\,{first}\\,{last}),{vf}"
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-i", str(src), "-map", "0:v:0", "-an", "-vf", vf,
           "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]  # fmt: skip
    raw = subprocess.run(cmd, capture_output=True, check=True, timeout=TIMEOUT_S).stdout
    return torch.frombuffer(bytearray(raw), dtype=torch.uint8).view(-1, height, width, 3)


def unreliable(found: list[Cutout], template: dict[str, Any], cfg: dict[str, Any]) -> bool:
    """Pure: detection fired far more often, or would cost far more SAM work, than any real
    Reel (`[cutouts] max_per_second`, `max_span_ratio`): it is reading the layout, not subjects."""
    if not found:
        return False
    fps = float(template["meta"]["fps"])
    seconds = float(template["meta"]["durationMs"]) / 1000
    span = sum((c.flash.zero if c.flash is not None else c.end) - c.start for c in found)
    too_many = len(found) / max(seconds, 1e-6) > float(cfg["max_per_second"])
    return too_many or span / max(seconds * fps, 1.0) > float(cfg["max_span_ratio"])


def add_cutouts(
    src: Path, template: dict[str, Any], out_dir: Path | None,
    titles: list[TitleSeed] | None = None, models: dict[str, Any] | None = None,
) -> None:  # fmt: skip
    """Detect cut-outs, append their layers to `template` (in place) and, when SAM 2.1 weights
    are installed and `out_dir` is given, write the subject mattes there."""
    began = time.monotonic()
    cfg = load_config()
    info = ingest(src, MediaLimits.load())
    ref_w, ref_h, fps = info.width or 0, info.height or 0, template["meta"]["fps"]
    boxes = [
        la["geometry"]["keyframes"][0] for la in template["layers"] if la["type"] == "video_region"
    ]
    if not boxes or not ref_w or not ref_h:
        return
    top = min(b["y"] for b in boxes) * ref_h // 2 * 2
    bottom = max(b["y"] + b["h"] for b in boxes) * ref_h // 2 * 2
    crop = (0, int(top), ref_w // 2 * 2, int(bottom - top))
    pw = cfg["detect_width"]
    ph = round(pw * crop[3] / crop[2] / 2) * 2
    crop_f = f"crop={crop[2]}:{crop[3]}:{crop[0]}:{crop[1]}"
    regions = regions_of(template, pw, ref_h)
    found = detect(decode(src, crop_f, pw, ph), regions, cfg)
    if unreliable(found, template, cfg):
        template["warnings"].append({
            "code": "LOW_CONFIDENCE",
            "message": f"Cut-out detection fired {len(found)} times: this layout (e.g. collage "
            "tiles switching) reads as cut-outs, so none were kept. Add real ones by hand.",
        })  # fmt: skip
        found = []
    rect = {"x": 0.0, "y": round(top / ref_h, 4), "w": 1.0, "h": round((bottom - top) / ref_h, 4)}
    slots = [la["slot"]["slotId"] for la in template["layers"] if la["type"] == "video_region"]
    first = 1 + max(
        (int(s.rsplit("_", 1)[1]) for s in slots if s.rsplit("_", 1)[1].isdigit()), default=0
    )
    model_dir = Path(cfg["model_dir"])
    sw = cfg["sam_width"]
    sh = round(sw * crop[3] / crop[2] / 2) * 2
    mattes: dict[int, torch.Tensor] = {}
    title_layers: list[Cutout] = []
    segmented = 0
    if titles and models and out_dir is not None and (model_dir / "model.safetensors").is_file():
        text_z = {
            la["id"]: la.get("zIndex", 0) for la in template["layers"] if la["type"] == "text"
        }
        for title in titles:
            if title.layer_id not in text_z:
                continue
            title_span = decode(src, crop_f, sw, sh, title.start, title.end - 1)
            anchors, ran = title_mattes.detect(title_span, title, crop, regions, pw, models, cfg)
            segmented += ran
            for anchor in anchors:
                if any(
                    c.start < anchor.end and anchor.start < c.end for c in [*found, *title_layers]
                ):
                    continue
                title_layers.append(Cutout(
                    anchor.start, anchor.end, anchor.mattes[0], anchor.start,
                    anchor.slot_id, "person", None, text_z[anchor.title_id] + 1,
                ))  # fmt: skip
                mattes.update(enumerate(anchor.mattes, anchor.start))
    layers = cutout_layers([*found, *title_layers], regions, rect, fps, first)
    clips_end = max(i for i, la in enumerate(template["layers"]) if la["type"] == "video_region")
    template["layers"][clips_end + 1 : clips_end + 1] = layers
    for la in layers:
        if la["cutout"]["subject"] == "object":
            template["warnings"].append({
                "code": "LOW_CONFIDENCE", "layerId": la["id"],
                "message": "Cut-out subject not identified ('object' is a placeholder): only a "
                "matte spanning the band's bottom edge (foreground) is recognised from pixels.",
            })  # fmt: skip
    if found and out_dir is not None and (model_dir / "model.safetensors").is_file():
        sam = Sam2Video(model_dir)
        for c in found:
            end = c.flash.zero if c.flash is not None else c.end
            span = decode(src, crop_f, sw, sh, c.start, end - 1)
            masks, ran = segment(span, c.seed, c.seed_frame - c.start, sam, cfg)
            for i, m in enumerate(masks, start=c.start):
                mattes[i] = mattes[i] | m if i in mattes else m
            segmented += ran
    if mattes and out_dir is not None:
        frames = _frame(template["meta"]["durationMs"], fps)
        write_matte(out_dir / MATTE_NAME, mattes, frames, crop, (ref_w, ref_h), fps)
    print(
        f"cutouts: {len(layers)} layers, {segmented} frames through SAM 2.1 "
        f"in {time.monotonic() - began:.1f} s"
    )
