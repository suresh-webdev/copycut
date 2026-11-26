"""Split a finished reference Reel back into the inputs its template expects.

A finished Reel has its title and its cut-out subjects baked into the pixels. To prove that the
template rebuilds EVERYTHING (not just the cuts), the reconstruction check needs:

- a **clean plate** video: the reference with the title removed and every cut-out subject
  replaced by the footage that was underneath it, and
- a **cut-outs** video with alpha: only the cut-out subjects, transparent elsewhere.

Both are derived from the reference alone, guided by the template:

- Title: a frame where the text is alone on the background gives the glyph mask; ffmpeg
  `removelogo` fills those pixels from their surroundings.
- Cut-outs: for each cut-out episode and each layer underneath it, a "plate" frame of that layer
  with no subject on it (just before the episode, or just after it) is frozen over the layer's
  rectangle. This relies on the underlying shots being locked-off, which the template states
  (`motion.type == "static"`); moving backgrounds would need real inpainting.
- Subject = where the reference differs from the clean plate (difference key).

This is validation tooling. Product cut-outs come from a segmentation model on the user's own
footage, not from difference keying.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

DIFF_THRESHOLD = 12  # per-channel 0-255 difference above which a pixel is cut-out subject
TEXT_THRESHOLD = 40  # luma above which a pixel on the bare background is title ink
WHITE_LUMA = 150  # luma above which a pixel can belong to a white-silhouette cut-out


@dataclass(frozen=True, slots=True)
class PlateJob:
    """Freeze `plate_frame`'s pixels inside the rectangle for frames first..last (inclusive)."""

    first: int
    last: int
    plate_frame: int
    x: int
    y: int
    w: int
    h: int


@dataclass(frozen=True, slots=True)
class Undo:
    """Negate the rectangle back for frames first..last (inclusive): a `negative` edit the
    reference already shows, so the render applying it again gives the reference back."""

    first: int
    last: int
    x: int
    y: int
    w: int
    h: int


@dataclass(frozen=True, slots=True)
class TextCleanup:
    mask_frame: int  # a frame showing the final text alone on the background
    first: int  # frames first..last (inclusive) get the text removed
    last: int


def ms_to_frame(ms: int, fps: float) -> int:
    """Round half up, same rule as the renderer and exporter (integer frame rates)."""
    return int((2 * ms * round(fps) + 1000) // 2000)


def _span(layer: dict[str, Any], fps: float) -> tuple[int, int]:
    return ms_to_frame(layer["startMs"], fps), ms_to_frame(layer["endMs"], fps)


def _regions(template: dict[str, Any]) -> list[dict[str, Any]]:
    return [la for la in template["layers"] if la["type"] == "video_region"]


def cutout_episodes(template: dict[str, Any], fps: float) -> list[tuple[int, int]]:
    """Frame ranges [start, end) where any cut-out is on screen; touching ranges are merged."""
    spans = sorted(_span(la, fps) for la in _regions(template) if "cutout" in la)
    merged: list[tuple[int, int]] = []
    for start, end in spans:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def plate_jobs(template: dict[str, Any], width: int, height: int, fps: float) -> list[PlateJob]:
    """Plates that erase every cut-out subject, in paint order (lower layers first)."""
    under = [la for la in _regions(template) if "cutout" not in la]
    order = sorted(range(len(under)), key=lambda i: (under[i].get("zIndex", 0), i))
    jobs: list[PlateJob] = []
    for ep_start, ep_end in cutout_episodes(template, fps):
        for i in order:
            layer = under[i]
            start, end = _span(layer, fps)
            first, last = max(start, ep_start), min(end, ep_end) - 1
            if first > last:
                continue
            # A subject-free frame of this layer: just before the episode if the layer was
            # already on screen, otherwise the first frame after the episode.
            plate = ep_start - 1 if start < ep_start else ep_end
            if not start <= plate < end:
                # the subject is on screen for the clip's whole life: nothing to erase it with,
                # so it stays in the plate (drawn twice) and lowers the score honestly
                print(f"plate: {layer['id']} has no subject-free frame; subject left in")
                continue
            box = layer["geometry"]["keyframes"][0]
            x = max(0, round(box["x"] * width))
            y = max(0, round(box["y"] * height))
            jobs.append(
                PlateJob(
                    first=first,
                    last=last,
                    plate_frame=plate,
                    x=x,
                    y=y,
                    w=min(width - x, round(box["w"] * width)),
                    h=min(height - y, round(box["h"] * height)),
                )
            )
    return jobs


def negative_undos(template: dict[str, Any], width: int, height: int, fps: float) -> list[Undo]:
    """Where a clip's `invert` track holds 1 (the `negative` preset), in frames and pixels."""
    out: list[Undo] = []
    for la in _regions(template):
        keys = (la.get("tracks") or {}).get("invert", [])
        if "cutout" in la or not keys:
            continue
        box = la["geometry"]["keyframes"][0]
        x, y = max(0, round(box["x"] * width)), max(0, round(box["y"] * height))
        w, h = min(width - x, round(box["w"] * width)), min(height - y, round(box["h"] * height))
        end = la["endMs"] - la["startMs"]
        for k, nxt in zip(keys, [*keys[1:], {"tMs": end}], strict=True):
            if k["v"] >= 1 and (k.get("ease") == "hold" or k is keys[-1]):
                first = ms_to_frame(la["startMs"] + k["tMs"], fps)
                last = ms_to_frame(la["startMs"] + nxt["tMs"], fps) - 1
                if last >= first and w > 0 and h > 0:
                    out.append(Undo(first, last, x, y, w, h))
    return out


def text_cleanup(template: dict[str, Any], fps: float) -> TextCleanup | None:
    """Where to read the title mask and which frames to clean. None if there is no text, or no
    frame shows it alone (then it stays in the plate).

    The mask frame must show the finished text with no footage on screen, so thresholding it
    yields the glyphs and nothing else.
    """
    texts = [la for la in template["layers"] if la["type"] == "text"]
    if not texts:
        return None
    region_spans = [_span(la, fps) for la in _regions(template)]
    first = min(_span(la, fps)[0] for la in texts)
    last = max(_span(la, fps)[1] for la in texts) - 1
    settled = max(
        ms_to_frame(la["startMs"] + la.get("animation", {}).get("durationMs", 0), fps)
        for la in texts
    )
    all_on = min(_span(la, fps)[1] for la in texts) - 1
    for frame in range(all_on, settled - 1, -1):
        if not any(start <= frame < end for start, end in region_spans):
            return TextCleanup(mask_frame=frame, first=first, last=last)
    # text always over footage (most Reels, unlike Himachal): it stays in the plate (drawn twice)
    print("plate: no frame shows the text alone on the background; text left in")
    return None


def still_args(reference: str, frame: int, out_png: str, vf_extra: str = "") -> list[str]:
    """ffmpeg argv: write one frame of the reference as PNG (optionally filtered)."""
    vf = f"select=eq(n\\,{frame})" + (f",{vf_extra}" if vf_extra else "")
    return ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", reference, "-vf", vf,
            "-frames:v", "1", out_png]  # fmt: skip


def text_mask_filter() -> str:
    """Glyph mask from a text-only frame: threshold, then grow to cover anti-aliased edges."""
    return f"format=gray,lut=y='if(gt(val,{TEXT_THRESHOLD}),255,0)',dilation,dilation,dilation"


def clean_plate_graph(
    jobs: list[PlateJob], text: TextCleanup | None, mask_png: str, undos: Sequence[Undo] = ()
) -> str:
    """filter_complex for the clean plate. Inputs: 0 = reference, 1.. = one PNG per job."""
    chain = "[0:v]format=yuv444p"
    if text is not None:
        chain += f",removelogo=f={mask_png}:enable='between(n,{text.first},{text.last})'"
    parts = [chain + "[v0]"]
    for i, job in enumerate(jobs):
        parts.append(f"[{i + 1}:v]format=yuv444p,crop={job.w}:{job.h}:{job.x}:{job.y}[p{i}]")
        parts.append(
            f"[v{i}][p{i}]overlay={job.x}:{job.y}:enable='between(n,{job.first},{job.last})'"
            f"[v{i + 1}]"
        )
    n = len(jobs)
    areas: dict[tuple[int, int, int, int], list[Undo]] = {}
    for u in undos:  # one negate per rectangle, enabled on all its frames (fast)
        areas.setdefault((u.x, u.y, u.w, u.h), []).append(u)
    for j, ((x, y, w, h), us) in enumerate(areas.items()):
        on = _between([(u.first, u.last + 1) for u in us])
        parts.append(
            f"[v{n + j}]split[a{j}][b{j}];[b{j}]crop={w}:{h}:{x}:{y},negate[n{j}];"
            f"[a{j}][n{j}]overlay={x}:{y}:enable='{on}'[v{n + j + 1}]"
        )
    parts.append(f"[v{n + len(areas)}]format=yuv420p[out]")
    return ";".join(parts)


def is_white_silhouette(layer: dict[str, Any]) -> bool:
    """A cut-out drawn as a white silhouette: the `silhouette_white` preset or the same tracks
    by hand (brightness 0 and invert 1 throughout; v8, v13, v15, v18, v32 write them so)."""
    if "cutout" not in layer:
        return False
    if any(u["name"] == "silhouette_white" for u in layer.get("presets", [])):
        return True
    tracks = layer.get("tracks") or {}
    dark = [k["v"] for k in tracks.get("brightness", [])]
    inverted = [k["v"] for k in tracks.get("invert", [])]
    return bool(dark and inverted) and set(dark) == {0} and set(inverted) == {1}


def white_ranges(template: dict[str, Any], fps: float) -> list[tuple[int, int]]:
    """Frame ranges [start, end) of cut-outs the template shows as a white silhouette."""
    return sorted(_span(la, fps) for la in _regions(template) if is_white_silhouette(la))


def _between(ranges: list[tuple[int, int]]) -> str:
    return "+".join(f"between(n,{start},{end - 1})" for start, end in ranges) or "0"


def cutouts_graph(episodes: list[tuple[int, int]], white: list[tuple[int, int]]) -> str:
    """filter_complex for the alpha cut-outs. Inputs: 0 = reference, 1 = clean plate.

    `white` are the frame ranges where the subject is a white silhouette: there the matte is
    also limited to bright pixels, so background drift cannot leak into the silhouette.
    """
    key = f"if(gt(val,{DIFF_THRESHOLD}),255,0)"
    return (
        "[0:v]format=gbrp,split=3[ref][rgb][lum];[1:v]format=gbrp[clean];"
        # a pixel is subject if ANY colour channel differs (dark subjects on dark plates barely
        # differ in brightness); an over-wide matte is harmless, it only re-shows the original
        "[ref][clean]blend=all_mode=difference,"
        f"lutrgb=r='{key}':g='{key}':b='{key}',format=gray,lut=y='if(gt(val,0),255,0)'[diff];"
        f"[lum]format=gray,lut=y='if(gt(val,{WHITE_LUMA}),255,0)'[bright];"
        f"[diff][bright]blend=all_mode=darken:enable='{_between(white)}',"
        # drop single-pixel speckle, grow over the subject's edge, soften by one pixel
        "erosion,dilation,dilation,dilation,boxblur=1:1,"
        f"lut=y=0:enable='not({_between(episodes)})'[matte];"
        "[rgb][matte]alphamerge,format=yuva420p,setparams=colorspace=bt709[out]"
    )


def matte_graph(episodes: list[tuple[int, int]]) -> str:
    """filter_complex for alpha cut-outs from a matte video (e.g. SAM 2.1 masks).
    Inputs: 0 = reference, 1 = grey matte of the same size and frame count."""
    return (
        "[0:v]format=gbrp[rgb];"
        f"[1:v]format=gray,lut=y=0:enable='not({_between(episodes)})'[matte];"
        "[rgb][matte]alphamerge,format=yuva420p,setparams=colorspace=bt709[out]"
    )
