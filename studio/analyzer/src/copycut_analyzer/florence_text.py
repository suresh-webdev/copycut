"""Stylised text the pixel paths miss (image-filled, translucent, behind the subject: v5's
"I DIED / ACCIDENT / HEAVEN"), found and read by Florence-2 base (MIT, pinned in
[models.florence2], loaded offline). Runs with the other model steps in `run.main`.

1. A frame every `sample_ms`: Florence-2 `<OCR_WITH_REGION>` gives each line and its box.
2. Readings of one text in consecutive samples (similar words, at the box last read) are
   linked; the most frequent reading and each side's median box are kept. A big text lasts
   while its colour mask keeps the letters of the frame it was read on. Only overlay-like
   text is kept (`_overlay_like`): signs and T-shirts in the footage move with the camera
   and are small; misreadings are often not Latin or crowd a narrow box.
3. Its start and end are snapped between samples to the frame where its box changes most
   (the text appearing or leaving changes the box at once).
4. Texts the pixel paths already have (a layer whose centre is inside the box, overlapping in
   time) are skipped: those paths measure colour, font and animation from the glyphs. A
   steady reading replaces brief or differently read layers inside its time (`_replaces`).
5. Colour is the median of the pixels farthest from the colour around the box; the font is
   the default family at weight 700 (no glyph mask to match against). An image-filled or
   translucent fill is not in the schema: each such layer carries an UNSUPPORTED_EFFECT
   warning instead; a text read in fewer than `steady_reads` samples a LOW_CONFIDENCE one.
6. Oversized display titles are verified by fixed chromatic glyphs. Their measured ink and
   precise span go to the foreground evidence check in title_mattes.py.
"""

from __future__ import annotations

import gc
import os
import subprocess
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

import torch

from copycut_media import MediaLimits

from .build import is_preview_watermark, ms
from .config import AnalyzerConfig
from .ingest import ingest
from .motion import moves_with_footage
from .overlay_text import _crop_frames
from .title_occlusion import TitleSeed, ink_colour, ink_mask, mask_iou, measure_ink

TIMEOUT_S = 600
MAX_LINE_HEIGHT = 0.3  # no text line is taller than this share of the frame (as text.py)


@dataclass(frozen=True)
class Seen:
    """One text across samples. Box in pixels; frames [start, end)."""

    words: str
    box: tuple[int, int, int, int]
    first: int  # first and last sampled frame it was read on
    last: int
    count: int


class Florence:
    """Florence-2 from local weights; offline flags are set before transformers is imported."""

    def __init__(self, model_dir: Path) -> None:
        if not (model_dir / "model.safetensors").is_file():
            raise SystemExit("florence_text: Florence-2 weights missing; run `make models` once")
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        import transformers  # heavy and network-capable: import only once offline is forced

        transformers.logging.set_verbosity_error()  # type: ignore[no-untyped-call]
        transformers.utils.logging.disable_progress_bar()  # type: ignore[no-untyped-call]
        torch.manual_seed(0)
        # on the Mac GPU in half precision it is ~7x faster than the CPU, same readings
        self.device = "mps" if torch.backends.mps.is_available() else "cpu"
        self.dtype = torch.float16 if self.device == "mps" else torch.float32
        model = transformers.Florence2ForConditionalGeneration.from_pretrained(
            model_dir, local_files_only=True, dtype=self.dtype
        )
        self.model = model.eval().to(self.device)  # type: ignore[no-untyped-call]
        self.processor = transformers.AutoProcessor.from_pretrained(  # type: ignore[no-untyped-call]
            model_dir, local_files_only=True
        )

    @torch.no_grad()
    def _infer(self, rgb: torch.Tensor, task: str) -> dict[str, Any]:
        raw_inputs = self.processor(text=task, images=rgb.permute(2, 0, 1), return_tensors="pt")
        inputs = {
            k: v.to(self.device, self.dtype) if v.dtype.is_floating_point else v.to(self.device)
            for k, v in raw_inputs.items()
        }
        ids = self.model.generate(**inputs, max_new_tokens=256, num_beams=3, do_sample=False)
        raw = self.processor.batch_decode(ids, skip_special_tokens=False)[0]
        h, w = rgb.shape[:2]
        result: dict[str, Any] = self.processor.post_process_generation(
            raw, task=task, image_size=(w, h)
        )[task]
        return result

    def read(self, rgb: torch.Tensor) -> list[tuple[str, tuple[int, int, int, int]]]:
        """(line, (x0, y0, x1, y1)) for every text line in an (h, w, 3) uint8 frame."""
        h, w = rgb.shape[:2]
        out = self._infer(rgb, "<OCR_WITH_REGION>")
        lines = []
        for label, quad in zip(out["labels"], out["quad_boxes"], strict=True):
            xs, ys = quad[0::2], quad[1::2]
            words = label.replace("</s>", "").replace("<s>", "").strip()
            x0, y0 = max(0, round(min(xs))), max(0, round(min(ys)))
            x1, y1 = min(w, round(max(xs))), min(h, round(max(ys)))
            if words and x1 - x0 >= 4 and y1 - y0 >= 4:  # a box that is inside the frame
                lines.append((words, (x0, y0, x1, y1)))
        return lines

    def people(self, rgb: torch.Tensor) -> list[list[int]]:
        """Ground prominently framed people for the title-occlusion probe."""
        h, w = rgb.shape[:2]
        out = self._infer(rgb, "<OD>")
        return [
            [max(0, x0), max(0, y0), min(w, x1), min(h, y1)]
            for (x0, y0, x1, y1), name in zip(out["bboxes"], out["labels"], strict=True)
            if name.lower() in {"person", "man", "woman", "boy", "girl"}
            and x1 - x0 >= 0.15 * w
            and y1 - y0 >= 0.40 * h
        ][:3]


def model_dir(models: dict[str, Any]) -> Path:
    return Path(os.environ.get("COPYCUT_MODELS_DIR") or models["dir"]).expanduser() / "florence2"


def _overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    """Intersection over union. A small reading inside a larger sign is a different line."""
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    intersection = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - intersection
    return intersection / union if union > 0 else 0.0


def _similar(a: str, b: str) -> bool:
    return SequenceMatcher(None, a.lower(), b.lower()).ratio() >= 0.6


Box = tuple[int, int, int, int]


def _same_place(a: Box, b: Box) -> bool:
    """Boxes overlapping by half, or each centred inside the other (a font change resizes a
    title around its centre: v16's narrow fonts after wide ones)."""

    def inside(p: Box, q: Box) -> bool:
        return q[0] <= (p[0] + p[2]) / 2 <= q[2] and q[1] <= (p[1] + p[3]) / 2 <= q[3]

    return _overlap(a, b) >= 0.5 or (inside(a, b) and inside(b, a))


def vote(readings: list[str]) -> str:
    """The most frequent reading; a tie goes to the longest (a letter misread in one sample
    is often right in another)."""
    return max(readings, key=lambda r: (readings.count(r), len(r)))


def median_box(boxes: list[Box]) -> Box:
    """Each side's median: a title whose font changes every few frames keeps its centre."""
    sides = [sorted(b[i] for b in boxes)[len(boxes) // 2] for i in range(4)]
    return sides[0], sides[1], sides[2], sides[3]


def link(samples: list[tuple[int, list[tuple[str, Box]]]], min_alnum_single: int,
         frame_height: int, big_text: float, min_letter_width: float,
         frame_width: int | None = None) -> list[Seen]:  # fmt: skip
    """Pure: readings in consecutive samples of one text → one Seen with the voted reading
    and the median box. Each reading is matched to the box last read, so a text whose size
    changes from sample to sample (v16's font cycling) stays one text."""
    open_: list[tuple[list[str], list[Box], int, int]] = []  # readings, boxes, first, last
    done: list[tuple[list[str], list[Box], int, int]] = []
    for frame, lines in samples:
        still = []
        for words, box in lines:
            match = next(
                (t for t in open_
                 if _same_place(t[1][-1], box) and _similar(vote(t[0]), words)),
                None,
            )  # fmt: skip
            if match is not None:
                open_.remove(match)
                still.append(([*match[0], words], [*match[1], box], match[2], frame))
            else:
                still.append(([words], [box], frame, frame))
        done.extend(open_)  # not read again in this sample: it has ended
        open_ = still
    done.extend(open_)
    seen = [Seen(vote(r), median_box(b), first, last, len(r)) for r, b, first, last in done]
    sure = [
        s
        for s in seen
        if _overlay_like(s, min_alnum_single, frame_height, big_text, min_letter_width)
        or (frame_width is not None and _display_title(s, frame_width, frame_height))
    ]
    return sorted(sure, key=lambda s: (s.first, s.box[1]))


def _overlay_like(
    s: Seen, min_alnum: int, frame_height: int, big_text: float, min_letter_width: float
) -> bool:
    """Overlay text, not scene text or a misreading: a line-sized box, mostly Latin letters or
    digits, and either read at the same place in two samples (scene text moves with the
    camera) or big with `min_alnum` letters (kinetic words can last a single sample)."""
    alnum = [ch for ch in s.words if ch.isalnum()]
    if s.box[3] - s.box[1] > MAX_LINE_HEIGHT * frame_height:
        return False  # a box as tall as the frame: the model inventing text on a dark frame
    if len(alnum) < 2 or sum(ch.isascii() for ch in alnum) < 0.9 * len(alnum):
        return False
    if s.box[2] - s.box[0] < min_letter_width * (s.box[3] - s.box[1]) * len(alnum):
        return False  # many letters in a narrow box: invented text (test3: "TELTEL..." 16 px wide)
    height = (s.box[3] - s.box[1]) / frame_height
    return (s.count >= 2 and height >= big_text / 2) or (
        height >= big_text and len(alnum) >= min_alnum
    )


def _display_title(seen: Seen, width: int, height: int) -> bool:
    """Wide uppercase words can exceed the normal line-height cap for text over footage."""
    x0, y0, x1, y1 = seen.box
    return (
        seen.count >= 2
        and len(seen.words) >= 4
        and seen.words.isascii()
        and seen.words.isalpha()
        and seen.words.isupper()
        and x1 - x0 >= 0.65 * width
        and MAX_LINE_HEIGHT * height < y1 - y0 <= 0.56 * height
    )


def _precise_title(
    src: Path, seen: Seen, width: int, height: int, fps: int, frames: int, layer_id: str,
) -> TitleSeed | None:  # fmt: skip
    x0, y0, x1, y1 = seen.box
    first = max(0, seen.first - fps)
    end = min(frames, seen.last + 2 * fps)
    # The proxy only needs solid ink and a normalized footprint, not glyph edges.
    proxy_w = min(360, x1 - x0)
    proxy_h = max(1, round((y1 - y0) * proxy_w / (x1 - x0)))
    proxy = _crop_frames(src, (x0, y0, x1 - x0, y1 - y0), first, end, fps, (proxy_w, proxy_h))
    ink = measure_ink(proxy, seen.first - first)
    if ink is None:
        return None
    hits = ink.glyph.nonzero()
    vy0, vx0 = hits.amin(0).tolist()
    vy1, vx1 = (hits.amax(0) + 1).tolist()
    box = (
        max(0, x0 + round(vx0 * (x1 - x0) / proxy_w)),
        max(0, y0 + round(vy0 * (y1 - y0) / proxy_h)),
        min(width, x0 + round(vx1 * (x1 - x0) / proxy_w)),
        min(height, y0 + round(vy1 * (y1 - y0) / proxy_h)),
    )
    return TitleSeed(layer_id, first + ink.start, first + ink.end, box, ink.colour)


def _frame(src: Path, frame: int, fps: int) -> torch.Tensor:
    data = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{frame / fps:.4f}", "-i", str(src),
         "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True, check=True, timeout=TIMEOUT_S,
    ).stdout  # fmt: skip
    if not data:  # past the stream's last frame (the container can claim more frames)
        return torch.empty(0, dtype=torch.uint8)
    return torch.frombuffer(bytearray(data), dtype=torch.uint8)


def _box_changes(
    src: Path, box: tuple[int, int, int, int], start: int, end: int, fps: int
) -> list[float]:
    """Mean |frame - previous| inside the box for frames start..end-1 (index 0 = start)."""
    x0, y0, x1, y1 = box
    w, h = max(2, x1 - x0), max(2, y1 - y0)
    data = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{max(0, start - 1) / fps:.4f}",
         "-i", str(src),
         "-frames:v", str(end - start + 1), "-vf", f"format=gray,crop={w}:{h}:{x0}:{y0}",
         "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        capture_output=True, check=True, timeout=TIMEOUT_S,
    ).stdout  # fmt: skip
    n = len(data) // (w * h)
    g = torch.frombuffer(bytearray(data[: n * w * h]), dtype=torch.uint8).view(n, h, w).float()
    return [float((g[i] - g[i - 1]).abs().mean()) for i in range(1, n)]


def _edge(src: Path, box: tuple[int, int, int, int], lo: int, hi: int, fps: int) -> int:
    """The frame in (lo, hi] where the box changes most: where the text appears or leaves."""
    if hi - lo <= 1:
        return hi
    changes = _box_changes(src, box, lo + 1, hi + 1, fps)
    return lo + 1 + max(range(len(changes)), key=changes.__getitem__) if changes else hi


def florence_text_layers(
    src: Path, template: dict[str, Any], width: int, height: int, fps: int, frames: int,
    cfg: dict[str, Any], models: dict[str, Any], first_number: int,
) -> tuple[list[dict[str, Any]], list[TitleSeed], list[str]]:  # fmt: skip
    """Text layers for stylised text the pixel paths did not find (see the module docstring),
    and the ids of pixel-path layers they replace."""
    reader = Florence(model_dir(models))
    step = max(1, round(cfg["sample_ms"] * fps / 1000))
    samples = []
    for f in range(0, frames, step):
        rgb = _frame(src, f, fps)
        if rgb.numel() == width * height * 3:
            samples.append((f, reader.read(rgb.view(height, width, 3))))
    found = link(samples, cfg["min_alnum_single"], height, cfg["big_text"],
                 cfg["min_letter_width"], width)  # fmt: skip
    del reader  # free the GPU for the next model (SAM 2.1 ran out of MPS memory after this)
    gc.collect()
    if torch.backends.mps.is_available():
        torch.mps.empty_cache()
    fills: dict[Seen, tuple[int, ...]] = {}
    for i, seen in enumerate(found):
        x0, y0, x1, y1 = seen.box
        mid = _frame(src, (seen.first + seen.last) // 2, fps).view(height, width, 3)
        fills[seen] = ink_colour(mid[y0:y1, x0:x1], cfg["ink_share"])
        if y1 - y0 >= cfg["big_text"] * height:
            found[i] = _extend(src, seen, fills[seen], step, frames, (width, height), fps, cfg)
            fills[found[i]] = fills[seen]
    have = [la for la in template["layers"] if la["type"] == "text"]
    reads = cfg["contradicting_reads"]
    replaced = [
        la["id"] for la in have
        if contradicted(la, samples, (width, height), fps, cfg["big_text"], reads)
    ]  # fmt: skip
    have = [la for la in have if la["id"] not in replaced]
    layers: list[dict[str, Any]] = []
    title_seeds = []
    for seen in found:
        display = _display_title(seen, width, height)
        layer_id = f"text_{first_number + len(layers)}"
        title = _precise_title(src, seen, width, height, fps, frames, layer_id) if display else None
        if display and title is None:
            continue
        start = _edge(src, seen.box, max(0, seen.first - step), seen.first, fps)
        end = _edge(src, seen.box, seen.last, min(frames - 1, seen.last + step), fps)
        x0, y0, x1, y1 = seen.box
        if title is None and _in_footage(src, seen.box, start, end, fps, (width, height), cfg):
            continue
        if title is not None:
            start, end = title.start, title.end
            x0, y0, x1, y1 = title.box
        under = [
            la for la in [*have, *layers]
            if x0 <= la["position"]["x"] * width <= x1 and y0 <= la["position"]["y"] * height <= y1
            and la["startMs"] < ms(end, fps) and ms(start, fps) < la["endMs"]
        ]  # fmt: skip
        span = ms(start, fps), ms(end, fps)
        if under and (any(la in layers for la in under)
                      or not _replaces(seen, under, span, cfg)):  # fmt: skip
            continue
        replaced += [la["id"] for la in under]
        have = [la for la in have if la not in under]
        if title is None:
            fill = fills[seen]
        else:
            fill = title.colour
            title_seeds.append(title)
        colour = "#" + "".join(f"{int(v):02X}" for v in fill)
        layers.append({
            "id": layer_id, "type": "text",
            "startMs": ms(start, fps), "endMs": ms(end, fps), "zIndex": 10,
            "text": seen.words, "editable": True,
            "position": {"x": round((x0 + x1) / 2 / width, 4),
                         "y": round((y0 + y1) / 2 / height, 4)},
            "style": {"fontFamily": cfg["font"], "weight": 900 if title else 700,
                      "sizeRel": round((y1 - y0) / cfg["cap_height_ratio"] / height, 4),
                      "color": colour, "letterSpacing": 0.0, "align": "center"},
            "animation": {"in": "none", "out": "none", "durationMs": 0},
            "_reads": seen.count,
        })  # fmt: skip
    return layers, title_seeds, replaced


def contradicted(
    layer: dict[str, Any], samples: list[tuple[int, list[tuple[str, Box]]]],
    size: tuple[int, int], fps: int, big_text: float, reads: int,
) -> bool:  # fmt: skip
    """Pure: a pixel-path text Florence never reads, while in at least `reads` samples, and
    half of those inside its time, it reads other big text at the layer's centre (v5: "fic."
    where the kinetic words "I THINK", "I DIED" are; Himachal's "HIMACHAL" is read there)."""
    width, height = size
    cx, cy = layer["position"]["x"] * width, layer["position"]["y"] * height
    inside = [lines for f, lines in samples if layer["startMs"] <= ms(f, fps) <= layer["endMs"]]
    other = 0
    for lines in inside:
        here = [(w, b) for w, b in lines if b[0] <= cx <= b[2] and b[1] <= cy <= b[3]]
        if any(_similar(w, layer["text"]) for w, _ in here):
            return False
        other += any(b[3] - b[1] >= big_text * height for _, b in here)
    return other >= reads and 2 * other >= len(inside)


def _in_footage(src: Path, box: Box, start: int, end: int, fps: int, size: tuple[int, int],
                cfg: dict[str, Any]) -> bool:  # fmt: skip
    """A sign or screen in the footage: its box moves with the picture around it (a box
    height of margin), measured on every other frame of up to `scene_frames`."""
    x0, y0, x1, y1 = box
    m = y1 - y0
    X0, Y0, X1, Y1 = max(0, x0 - m), max(0, y0 - m), min(size[0], x1 + m), min(size[1], y1 + m)
    rgb = _crop_frames(
        src, (X0, Y0, X1 - X0, Y1 - Y0), start, min(end, start + cfg["scene_frames"]), fps
    )
    grey = rgb.float().mean(-1)[::2]
    hole = (x0 - X0, y0 - Y0, x1 - x0, y1 - y0)
    return moves_with_footage(grey, hole, cfg["scene_around"], cfg["scene_alike"])


def _replaces(
    seen: Seen, under: list[dict[str, Any]], span: tuple[int, int], cfg: dict[str, Any]
) -> bool:
    """A text the pixel paths already have keeps their layer: they measure font, colour and
    animation from the glyphs. Florence's text (shown over `span`, ms) replaces them only when
    read alike in `steady_reads` samples and each lies `replace_inside` within that time and
    reads otherwise or covers under half of it (v16: a font-cycling "Konkan" read as "INKS").
    Other layers stay: Himachal's scrambling "HIMACHAL" read "BVIVC2AN" for its first 0.6 s,
    v2's subtitle half under a sign in the footage."""
    if seen.count < cfg["steady_reads"]:
        return False
    for la in under:
        length = la["endMs"] - la["startMs"]
        inside = min(la["endMs"], span[1]) - max(la["startMs"], span[0])
        if inside < cfg["replace_inside"] * length:
            return False
        if _similar(la["text"], seen.words) and length >= (span[1] - span[0]) / 2:
            return False
    return True


def _extend(src: Path, seen: Seen, fill: tuple[int, ...], step: int, frames: int,
            size: tuple[int, int], fps: int, cfg: dict[str, Any]) -> Seen:  # fmt: skip
    """A big text's samples before and after: still there while its colour mask keeps the
    letters of the frame it was read on (test3's flag-textured "CHINA" is read in one sample
    of six; re-reading the mask gives "CXITA", "FAITH", so only its shape is compared)."""
    width, height = size
    x0, y0, x1, y1 = seen.box
    close = round(cfg["mask_close"] * (y1 - y0))

    def mask(f: int) -> torch.Tensor | None:
        rgb = _frame(src, f, fps)
        if rgb.numel() != width * height * 3:
            return None
        return ink_mask(rgb.view(height, width, 3)[y0:y1, x0:x1], fill, cfg["mask_distance"], close)

    ref = mask(seen.first)
    ends = {-1: seen.first, 1: seen.last}
    for direction in (-1, 1):
        f = ends[direction] + direction * step
        while ref is not None and 0 <= f < frames:
            m = mask(f)
            if m is None or mask_iou(ref, m) < cfg["mask_same"]:
                break
            ends[direction] = f
            f += direction * step
    return Seen(seen.words, seen.box, ends[-1], ends[1], seen.count)


def add_to_template(src: Path, template: dict[str, Any], cfg: AnalyzerConfig) -> list[TitleSeed]:
    """Add OCR text and return verified chromatic titles for foreground analysis."""
    info = ingest(src, MediaLimits.load())  # the file's own size (meta is the canvas)
    if not info.width or not info.height:
        return []
    fps = template["meta"]["fps"]
    frames = round(template["meta"]["durationMs"] * fps / 1000)
    numbers = [int(la["id"].rsplit("_", 1)[1]) for la in template["layers"]
               if la["type"] == "text" and la["id"].rsplit("_", 1)[-1].isdigit()]  # fmt: skip
    found, titles, replaced = florence_text_layers(
        src, template, info.width, info.height, fps, frames,
        cfg.florence_text, cfg.models, max(numbers, default=0) + 1,
    )  # fmt: skip
    found = [layer for layer in found if not is_preview_watermark(layer)]
    template["layers"] = [la for la in template["layers"] if la["id"] not in replaced]
    template["warnings"] = [w for w in template["warnings"] if w.get("layerId") not in replaced]
    template["layers"].extend(found)
    for la in found:
        if la.pop("_reads") < cfg.florence_text["steady_reads"]:
            template["warnings"].append({
                "code": "LOW_CONFIDENCE", "layerId": la["id"],
                "message": "The words were read in only one or two frames: check the spelling.",
            })  # fmt: skip
        template["warnings"].append({
            "code": "UNSUPPORTED_EFFECT", "layerId": la["id"],
            "message": "OCR text uses an approximate font and solid fill. "
            "Translucent, textured or outlined styling may need review.",
        })  # fmt: skip
    print(f"florence text: {len(found)} layers, {len(replaced)} pixel-path layers replaced")
    return [title for title in titles if any(t["id"] == title.layer_id for t in found)]
