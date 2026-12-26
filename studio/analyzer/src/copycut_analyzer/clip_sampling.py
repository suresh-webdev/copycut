"""Find clean reference crops in shaped layers and through gaps between overlays."""

from __future__ import annotations

import itertools
import math
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageFilter

Rect = tuple[int, int, int, int]
Box = tuple[float, float, float, float]
RASTER_SIZE = 96
SUPPORTED_SHAPES = {"polygon", "tiles"}
# tracks at rest at 0: a frame with one of them on shows the shot in another look
ALTERED = ("motionSmear", "radialSmear", "blur", "sliceAmount", "invert")
# A brightness over this is a shot's over-exposed entry (v7's panels at 8), not a grade.
WASHED = 2.0


def easing(name: str | None, p: float) -> float:
    """Renderer keyframe easing over an interval."""
    match name:
        case "hold":
            return 0.0
        case "easeIn":
            return p**3
        case "easeOut":
            return 1 - (1 - p) ** 3
        case "easeInOut":
            return 4 * p**3 if p < 0.5 else 1 - (-2 * p + 2) ** 3 / 2
        case _:
            return p


def track_at(layer: dict[str, Any], key: str, t_ms: float, rest: float) -> float:
    """A block track's value at a layer time, as the renderer reads it; `rest` without one."""
    keys = layer.get("tracks", {}).get(key)
    if not keys:
        return rest
    t_ms += 1  # renderer's whole-millisecond keyframe rounding tolerance
    if t_ms <= keys[0]["tMs"]:
        return float(keys[0]["v"])
    for a, b in itertools.pairwise(keys):
        if t_ms < b["tMs"]:
            p = easing(a.get("ease"), (t_ms - a["tMs"]) / (b["tMs"] - a["tMs"]))
            return float(a["v"] + p * (b["v"] - a["v"]))
    return float(keys[-1]["v"])


def progress(layer: dict[str, Any], t_ms: float) -> float:
    return track_at(layer, "clipProgress", t_ms, 1.0)


def shaped(layer: dict[str, Any]) -> bool:
    return layer.get("clip", {}).get("shape") in SUPPORTED_SHAPES


def _box_at(keys: list[dict[str, Any]], t_ms: float) -> Box:
    keys = sorted(keys, key=lambda k: k["tMs"])
    if t_ms <= keys[0]["tMs"]:
        k = keys[0]
    elif t_ms >= keys[-1]["tMs"]:
        k = keys[-1]
    else:
        a, b = next((a, b) for a, b in itertools.pairwise(keys) if t_ms < b["tMs"])
        p = easing(a.get("ease"), (t_ms - a["tMs"]) / (b["tMs"] - a["tMs"]))
        return tuple(a[c] + p * (b[c] - a[c]) for c in "xywh")
    return k["x"], k["y"], k["w"], k["h"]


def coverage_boxes(layer: dict[str, Any], frame: int, fps: int) -> tuple[Box, Box]:
    """Layer geometry and its rectangular mask intersection, in normalized canvas units."""
    t = (frame - frame_number(layer["startMs"], fps)) * 1000 / fps
    geometry = _box_at(layer["geometry"]["keyframes"], t)
    boxes = [geometry, (0.0, 0.0, 1.0, 1.0)]
    if "mask" in layer:
        boxes.append(_box_at(layer["mask"]["keyframes"], t))
    x0 = max(b[0] for b in boxes)
    y0 = max(b[1] for b in boxes)
    x1 = min(b[0] + b[2] for b in boxes)
    y1 = min(b[1] + b[3] for b in boxes)
    return geometry, (x0, y0, x1 - x0, y1 - y0)


def raster(
    layer: dict[str, Any], t_ms: float, size: tuple[int, int], geometry: Box, visible: Box
) -> Image.Image:
    """Paint the declared footage coverage in reference-canvas coordinates."""
    image = Image.new("L", size)

    def rectangle(paint: Image.Image, box: Box) -> None:
        x, y, w, h = box
        if w > 0 and h > 0:
            ImageDraw.Draw(paint).rectangle(
                (
                    math.floor(x * size[0]), math.floor(y * size[1]),
                    math.ceil((x + w) * size[0]) - 1, math.ceil((y + h) * size[1]) - 1,
                ),
                fill=255,
            )  # fmt: skip

    clip = layer["clip"] if shaped(layer) else {}
    p = progress(layer, t_ms) if clip else 1.0
    if p >= 1:
        rectangle(image, visible)
        return image
    x, y, w, h = geometry
    if clip["shape"] == "tiles":
        order = clip.get("order", [])
        cols, rows = clip.get("cols", 1), clip.get("rows", 1)
        shown = min(len(order), math.floor(max(0, p) * len(order)) + 1)
        for index in order[:shown]:
            tile = (
                x + w * (index % cols) / cols,
                y + h * (index // cols) / rows,
                w / cols,
                h / rows,
            )
            rectangle(image, tile)
    elif p > 0:
        cx, cy = clip.get("cx", 0.5), clip.get("cy", 0.5)
        points = [
            (((u - cx) * p + cx) * w + x, ((v - cy) * p + cy) * h + y)
            for u, v in clip.get("points", [])
        ]
        if len(points) >= 3:
            ImageDraw.Draw(image).polygon([(u * size[0], v * size[1]) for u, v in points], fill=255)
    window = Image.new("L", size)
    rectangle(window, visible)
    return ImageChops.darker(image, window)


def _best_rectangle(image: Image.Image) -> Rect:
    """Largest rectangle of visible pixels by running a maximal histogram per row."""
    width, height = image.size
    heights = [0] * (width + 1)
    pixels = image.tobytes()
    best: Rect = (0, 0, 0, 0)
    area = 0
    for y in range(height):
        for x in range(width):
            heights[x] = heights[x] + 1 if pixels[y * width + x] else 0
        stack: list[tuple[int, int]] = []
        for x, h in enumerate(heights):
            left = x
            while stack and h < stack[-1][1]:
                left, previous = stack.pop()
                candidate = previous * (x - left)
                if candidate > area:
                    area = candidate
                    best = (left, y + 1 - previous, x, y + 1)
            if not stack or h > stack[-1][1]:
                stack.append((left, h))
    return best


def samples(
    layer: dict[str, Any],
    above: list[dict[str, Any]],
    span: tuple[int, int],
    width: int,
    height: int,
    fps: int,
) -> dict[int, Rect]:
    """Largest clean rectangle per frame, after masking and higher opaque footage."""
    size = min(width, RASTER_SIZE), min(height, RASTER_SIZE)
    start = frame_number(layer["startMs"], fps)
    stack = [(other, frame_number(other["startMs"], fps), frame_number(other["endMs"], fps))
             for other in above if "cutout" not in other]  # fmt: skip
    result = {}
    for frame in range(*span):
        geometry, visible = coverage_boxes(layer, frame, fps)
        image = raster(layer, (frame - start) * 1000 / fps, size, geometry, visible)
        for other, begin, end in stack:
            if begin <= frame < end:
                geometry, visible = coverage_boxes(other, frame, fps)
                image = ImageChops.subtract(
                    image, raster(other, (frame - begin) * 1000 / fps, size, geometry, visible)
                )
        # Raster rounding can include a pixel from across a boundary. Stay one cell inside.
        x0, y0, x1, y1 = _best_rectangle(image.filter(ImageFilter.MinFilter(3)))
        result[frame] = (
            math.ceil(x0 * width / size[0]), math.ceil(y0 * height / size[1]),
            math.floor(x1 * width / size[0]), math.floor(y1 * height / size[1]),
        )  # fmt: skip
    return result


def frame_number(t_ms: float, fps: int) -> int:
    return math.floor(t_ms * fps / 1000 + 0.5)


def span_for(
    layer: dict[str, Any],
    layers: list[dict[str, Any]],
    index: int,
    fps: int,
    width: int,
    height: int,
) -> tuple[tuple[int, int], dict[int, Rect] | None]:
    """Use shaped sampling when this footage is shaped or a shaped overlay intersects its span."""
    z = layer.get("zIndex", 0)
    above = [
        other for i, other in enumerate(layers)
        if (other.get("zIndex", 0), i) > (z, index)
        and layer["startMs"] < other["endMs"] and other["startMs"] < layer["endMs"]
    ]  # fmt: skip
    start, end = (frame_number(layer[key], fps) for key in ("startMs", "endMs"))
    span = (start, max(start + 1, end))
    if not shaped(layer) and not any(shaped(other) for other in above):
        return span, None
    return span, samples(layer, above, span, width, height, fps)


def clear_run(layer: dict[str, Any], span: tuple[int, int], fps: int) -> tuple[int, int]:
    """The longest run of the span's frames that show the shot as it is, when it has one: its
    own clip shape fully open (through a clip still opening the crop is a sliver of the shot,
    or the shot shown early in another look: v30's phone screen, grey and faint in a window
    before its cut), no smear, blur or slices on it (a transition's frames), not a negative
    and not hidden (v6's opener: black and negative frames between the picture's), not
    over-exposed (v7's panels enter washed out). A clip that never opens fully (v7's leaning
    bands) still leaves out the frames that fail the other tests."""
    start = frame_number(layer["startMs"], fps)

    def plain(frame: int) -> bool:
        t = (frame - start) * 1000 / fps
        return (
            not any(track_at(layer, key, t, 0.0) for key in ALTERED)
            and track_at(layer, "opacity", t, 1.0) > 0
            and track_at(layer, "brightness", t, 1.0) <= WASHED
        )

    def clear(frame: int) -> bool:
        t = (frame - start) * 1000 / fps
        return (not shaped(layer) or progress(layer, t) >= 1) and plain(frame)

    frames = range(*span)
    opened = [f for f in frames if clear(f)] or [f for f in frames if plain(f)]
    groups = itertools.groupby(enumerate(opened), lambda p: p[1] - p[0])
    runs = [[f for _, f in g] for _, g in groups]
    longest = max(runs, key=len, default=None)
    return (longest[0], longest[-1] + 1) if longest else span


def own_subject(above: dict[str, Any], layer: dict[str, Any], frame: int, fps: int) -> bool:
    """Whether `above` is a cut-out of `layer`'s own footage laid where the layer has it, in
    the layer's own look or hidden on this frame: a subject kept in front of a title (v6's
    peak, v22's people) shows nothing the shot under it does not."""
    same = above.get("cutout", {}).get("continues") == layer["slot"]["slotId"]
    if not same or above["geometry"] != layer["geometry"]:
        return False
    t = (frame - frame_number(above["startMs"], fps)) * 1000 / fps
    return "tracks" not in above or track_at(above, "opacity", t, 1.0) <= 0
