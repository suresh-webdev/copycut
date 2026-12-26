"""Slot signatures: what each shot shows, how its camera moves, its colour, and reference-frame
embeddings (CLAUDE.md §5.1 step 7).

The reference crop stays inside the footage box and mask. For polygon and tile clips, it
also accounts for shaped footage and overlaid video regions.

- Frames: start / mid / end of the clip, a few frames away from its cuts. Where the visible
  rectangle is too small (a band still opening) the clip's most visible frame stands in.
- `shotType`, `subject`: SigLIP 2 zero-shot over the schema's enum values, with generic prompt
  templates from analyzer_config.toml [signatures.prompts]. Tall or wide crops are embedded as
  a few near-square tiles (the model squashes everything to a square) and averaged.
- `motion`: camera motion (motion.py) on a small greyscale proxy, inside the rectangle that
  is visible on every frame of the clip.
- `colorMood`: average colour of the sampled crops, classified with the [mood] thresholds.
- `refFrames`: L2-normalised SigLIP 2 image embeddings, stored next to the template (see
  `save_npz`), never in the JSON.

The model runs offline from local weights only; nothing here touches the network.
"""

from __future__ import annotations

import itertools
import math
import os
import struct
import subprocess
import zipfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Protocol

import torch

from copycut_media import MediaLimits

from . import clip_sampling
from .build import colour_mood
from .clip_sampling import frame_number as _frame
from .ingest import ingest
from .motion import camera_motion

TIMEOUT_S = 600
POSITIONS = ("start", "mid", "end")
Rect = tuple[int, int, int, int]  # x0, y0, x1, y1 in reference pixels (x1, y1 exclusive)


class Embedder(Protocol):
    """Image/text embedding model (SigLIP 2 in production, a fake in unit tests)."""

    scale: float  # logit scale: softmax temperature for zero-shot labels

    def images(self, crops: Sequence[torch.Tensor]) -> torch.Tensor:
        """(n, dim) L2-normalised embeddings of HxWx3 uint8 crops."""
        ...

    def texts(self, prompts: Sequence[str]) -> torch.Tensor:
        """(n, dim) L2-normalised embeddings of prompts."""
        ...


class Siglip:
    """SigLIP 2 from local weights. Offline flags are set before transformers is imported."""

    def __init__(self, model_dir: Path) -> None:
        if not (model_dir / "model.safetensors").is_file():
            raise SystemExit("signatures: SigLIP 2 weights missing; run `make models` once")
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        import transformers  # heavy and network-capable: import only once offline is forced

        transformers.logging.set_verbosity_error()  # type: ignore[no-untyped-call]
        transformers.utils.logging.disable_progress_bar()  # type: ignore[no-untyped-call]
        torch.manual_seed(0)
        torch.use_deterministic_algorithms(True, warn_only=True)
        self.device = "mps" if torch.backends.mps.is_available() else "cpu"
        model = transformers.AutoModel.from_pretrained(model_dir, local_files_only=True)
        # half precision on the GPU is ~3x faster with the same embeddings (cosine 1.0000)
        self.dtype = torch.float16 if self.device == "mps" else torch.float32
        self.model = model.eval().to(self.device, self.dtype)
        self.processor = transformers.AutoProcessor.from_pretrained(  # type: ignore[no-untyped-call]
            model_dir, local_files_only=True
        )
        self.scale = float(self.model.logit_scale.detach().float().exp())

    @torch.no_grad()
    def images(self, crops: Sequence[torch.Tensor]) -> torch.Tensor:
        out = []
        for i in range(0, len(crops), 64):
            batch = [c.permute(2, 0, 1).contiguous() for c in crops[i : i + 64]]
            pixels = self.processor(images=batch, return_tensors="pt")["pixel_values"]
            feats = self.model.get_image_features(pixel_values=pixels.to(self.device, self.dtype))
            out.append(_unit(feats.pooler_output.float().cpu()))
        return torch.cat(out) if out else torch.zeros(0, 1)

    @torch.no_grad()
    def texts(self, prompts: Sequence[str]) -> torch.Tensor:
        # SigLIP was trained on lower-case text padded to 64 tokens
        tokens = self.processor(
            text=[p.lower() for p in prompts], padding="max_length", max_length=64,
            return_tensors="pt",
        )  # fmt: skip
        feats = self.model.get_text_features(**{k: v.to(self.device) for k, v in tokens.items()})
        return _unit(feats.pooler_output.float().cpu())


def model_dir(models: dict[str, Any]) -> Path:
    """Local SigLIP 2 folder: [models] dir (or COPYCUT_MODELS_DIR) / siglip2."""
    return Path(os.environ.get("COPYCUT_MODELS_DIR") or models["dir"]).expanduser() / "siglip2"


def _unit(x: torch.Tensor) -> torch.Tensor:
    out: torch.Tensor = x / x.norm(dim=-1, keepdim=True).clamp_min(1e-12)
    return out


# --- where to look ------------------------------------------------------------------------------


def visible_rect(layer: dict[str, Any], frame: int, fps: int, width: int, height: int) -> Rect:
    """Pixel rectangle of a layer's footage on one frame: geometry clipped by its mask."""
    _, (x, y, w, h) = clip_sampling.coverage_boxes(layer, frame, fps)
    return (
        math.ceil(x * width), math.ceil(y * height), int((x + w) * width), int((y + h) * height),
    )  # fmt: skip


def _inset(r: Rect, px: int) -> Rect:
    return r[0] + px, r[1] + px, r[2] - px, r[3] - px


def _size(r: Rect) -> tuple[int, int]:
    return max(0, r[2] - r[0]), max(0, r[3] - r[1])


def sample_frames(start: int, end: int, margin: int) -> tuple[int, int, int]:
    """Start / mid / end frames of [start, end), kept `margin` frames from the cuts when the
    clip is long enough (a 4-frame clip keeps 1)."""
    n = end - start
    m = min(margin, max(0, (n - 1) // 3))
    return start + m, start + n // 2, max(start, end - 1 - m)


def free_span(
    layer: dict[str, Any], layers: list[dict[str, Any]], fps: int, width: int, height: int
) -> tuple[int, int]:
    """Longest run of the layer's frames that no layer above it (higher zIndex, e.g. a cut-out
    or a strip) overlaps: what moves there is not this footage. All frames when none is free."""
    start = _frame(layer["startMs"], fps)
    end = max(start + 1, _frame(layer["endMs"], fps))
    above = [la for la in layers if la.get("zIndex", 0) > layer.get("zIndex", 0)]

    def covered(f: int) -> bool:
        a = visible_rect(layer, f, fps, width, height)
        for la in above:
            shown = _frame(la["startMs"], fps) <= f < _frame(la["endMs"], fps)
            if shown and not clip_sampling.own_subject(la, layer, f, fps):
                b = visible_rect(la, f, fps, width, height)
                if min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1]):
                    return True
        return False

    free = [f for f in range(start, end) if not covered(f)]
    # consecutive frames share f - index: group them into runs
    runs = [[f for _, f in g] for _, g in itertools.groupby(enumerate(free), lambda p: p[1] - p[0])]
    longest = max(runs, key=len, default=None)
    return (longest[0], longest[-1] + 1) if longest else (start, end)


def plan_crops(
    layer: dict[str, Any], span: tuple[int, int], fps: int, width: int, height: int,
    cfg: dict[str, Any], clean_rects: dict[int, Rect] | None = None,
) -> tuple[list[tuple[int, Rect]], bool]:  # fmt: skip
    """(frame, rect) for start/mid/end of `span`, and whether the footage is big enough."""
    start, end = span
    boxes = (
        clean_rects
        if clean_rects is not None
        else {f: visible_rect(layer, f, fps, width, height) for f in range(start, end)}
    )
    rects = {f: _inset(r, cfg["inset_px"]) for f, r in boxes.items()}
    sizes = {f: _size(r) for f, r in rects.items()}
    areas = {f: w * h for f, (w, h) in sizes.items() if w and h}
    if not areas:
        return [], False
    best = max(areas, key=lambda f: (min(sizes[f]) >= cfg["min_crop_px"], areas[f]))
    out = []
    for f in sample_frames(start, end, cfg["margin_frames"]):
        if min(sizes[f]) < cfg["min_crop_px"]:
            f = best  # the most visible frame of the clip stands in
        out.append((f, rects[f]))
    return out, min(sizes[best]) >= cfg["min_crop_px"]


def tiles(crop: torch.Tensor, max_aspect: float, max_tiles: int) -> list[torch.Tensor]:
    """A long crop as near-square tiles along its long side (the model squashes to a square)."""
    h, w = crop.shape[0], crop.shape[1]
    long, short = max(h, w), max(1, min(h, w))
    k = min(max_tiles, max(1, math.ceil(long / short / max_aspect)))
    side = long / k
    out = []
    for i in range(k):
        a, b = round(i * side), round((i + 1) * side)
        out.append(crop[a:b] if h >= w else crop[:, a:b])
    return out


# --- decoding -----------------------------------------------------------------------------------


# swscale's default yuv -> rgb24 comes out ~2 levels dark and shares one colour sample between
# two pixels; the footage matcher reads its looks frames with the exact path too
_EXACT_RGB = "scale=flags=accurate_rnd+full_chroma_int,format=rgb24"


def _ffmpeg(src: Path, graph: str, pix_fmt: str) -> list[str]:
    return [
        "ffmpeg", "-nostdin", "-v", "error", "-i", str(src), "-map", "0:v:0", "-an",
        "-vf", graph, "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", pix_fmt, "-",
    ]  # fmt: skip


def crops_at(
    src: Path, wants: dict[int, list[Rect]], width: int, height: int
) -> dict[int, list[torch.Tensor]]:
    """Full-resolution RGB crops (HxWx3 uint8) of selected frames, cropped as each frame is
    read so only the crops stay in memory. Every frame is decoded and the unwanted ones are
    skipped here: ffmpeg's `select` expression overflows with a hundred-odd frame numbers."""
    if not wants:
        return {}
    size = width * height * 3
    out: dict[int, list[torch.Tensor]] = {}
    proc = subprocess.Popen(
        _ffmpeg(src, _EXACT_RGB, "rgb24"), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
    )
    last = b""
    try:
        assert proc.stdout is not None  # noqa: S101 - set by stdout=PIPE
        for f in range(max(wants) + 1):
            buf = proc.stdout.read(size)
            if len(buf) < size:
                # the container's duration can promise a frame or two the stream lacks:
                # those show the last frame, as a player holds it
                if not last:
                    break
                buf = last
            last = buf
            if f in wants:
                img = torch.frombuffer(bytearray(buf), dtype=torch.uint8).view(height, width, 3)
                out[f] = [img[r[1] : r[3], r[0] : r[2]].clone() for r in wants[f]]
    finally:
        proc.kill()
        proc.wait(timeout=TIMEOUT_S)
    return out


def grey_proxy(src: Path, width: int, height: int, proxy_width: int) -> torch.Tensor:
    """(frames, h, w) uint8 luma of the whole Reel at `proxy_width`, area-scaled."""
    pw = min(width, proxy_width) // 2 * 2
    ph = round(height * pw / width / 2) * 2
    data = subprocess.run(
        _ffmpeg(src, f"scale={pw}:{ph}:flags=area,format=gray", "gray"),
        capture_output=True, check=True, timeout=TIMEOUT_S,
    ).stdout  # fmt: skip
    n = len(data) // (pw * ph)
    return torch.frombuffer(bytearray(data[: n * pw * ph]), dtype=torch.uint8).view(n, ph, pw)


# --- labels, colour, embeddings -----------------------------------------------------------------


def class_embeddings(embedder: Embedder, prompts: dict[str, list[str]]) -> torch.Tensor:
    """One embedding per class: the normalised mean of its prompt embeddings."""
    return torch.stack([_unit(embedder.texts(p).mean(0)) for p in prompts.values()])


def text_rows(
    texts: list[dict[str, Any]], frames: range, fps: int, height: int, pad: int
) -> list[tuple[int, int]]:
    """Pixel rows covered by the template's own text layers on any of `frames` (its position
    and size). Template text is not footage: it must not decide a slot's label or motion."""
    t0, t1 = frames.start * 1000 / fps, frames.stop * 1000 / fps
    out = []
    for la in texts:
        # a pinned text stands in one part of the picture, not at its `position`: its rows stay
        # (v23's roadside lettering spans 30% of the rows beside the car the shot is about)
        if la["startMs"] < t1 and la["endMs"] > t0 and "position" in la and "pin" not in la:
            half = 0.5 * la["style"]["sizeRel"] * la["style"].get("scaleY", 1.0) * height + pad
            y = la["position"]["y"] * height
            out.append((int(y - half), math.ceil(y + half)))
    return out


def without_rows(
    image: torch.Tensor, axis: int, top: int, rows: list[tuple[int, int]], scale: float,
    min_rows: int,
) -> torch.Tensor:  # fmt: skip
    """`image` without the given reference-pixel rows. Its row `axis` starts at reference row
    `top` and has `scale` image rows per reference row. Unchanged when fewer than `min_rows`
    rows would be left."""
    keep = [
        i for i in range(image.shape[axis]) if not any(a <= top + i / scale < b for a, b in rows)
    ]
    if len(keep) < min_rows or len(keep) == image.shape[axis]:
        return image
    return image.index_select(axis, torch.tensor(keep))


def zero_shot(
    image: torch.Tensor, classes: torch.Tensor, names: list[str], scale: float
) -> tuple[str, float]:
    """(label, probability) of one image embedding against class embeddings (softmax)."""
    probs = torch.softmax(scale * classes @ image, dim=0)
    best = int(probs.argmax())
    return names[best], round(float(probs[best]), 4)


def mean_mood(crops: Sequence[torch.Tensor], cfg_mood: dict[str, Any]) -> str:
    """colorMood of RGB crops, through the same YUV (BT.601, 8-bit) thresholds as before."""
    px = torch.cat([c.reshape(-1, 3).float() for c in crops])
    r, g, b = px.mean(0).tolist()
    luma = 16 + (65.481 * r + 128.553 * g + 24.966 * b) / 255
    u = (-37.797 * r - 74.203 * g + 112.0 * b) / 255
    v = (112.0 * r - 93.786 * g - 18.214 * b) / 255
    return colour_mood(luma, u, v, cfg_mood)


def frame_embeddings(
    embedder: Embedder, images: list[list[torch.Tensor]], cfg: dict[str, Any]
) -> list[list[torch.Tensor]]:
    """Per layer, one embedding per crop: the normalised mean of its tiles' embeddings. All
    tiles go to the model in one call (batching is what keeps this step fast)."""
    cut = [
        [tiles(img, cfg["tile_max_aspect"], cfg["max_tiles"]) for img in layer] for layer in images
    ]
    tiles_all = [t for layer in cut for parts in layer for t in parts]
    flat = embedder.images(tiles_all) if tiles_all else torch.empty(0)
    out, i = [], 0
    for layer in cut:
        embs = []
        for parts in layer:
            embs.append(_unit(flat[i : i + len(parts)].mean(0)))
            i += len(parts)
        out.append(embs)
    return out


def clip_motion(
    layer: dict[str, Any], span: tuple[int, int], grey: torch.Tensor,
    texts: list[dict[str, Any]], fps: int, width: int, height: int, cfg: dict[str, Any],
    clean_rects: dict[int, Rect] | None = None,
) -> dict[str, Any] | None:  # fmt: skip
    """Camera motion of a layer over `span`, inside the rectangle visible on all those frames,
    without the rows of template text shown meanwhile."""
    start, end = span
    boxes = (
        clean_rects.values()
        if clean_rects is not None
        else (visible_rect(layer, f, fps, width, height) for f in range(start, end))
    )
    stable = [_inset(rect, cfg["inset_px"]) for rect in boxes]
    scale = grey.shape[2] / width
    x0, y0 = (math.ceil(max(r[i] for r in stable) * scale) for i in (0, 1))
    x1, y1 = (int(min(r[i] for r in stable) * scale) for i in (2, 3))
    if x1 <= x0 or y1 <= y0:
        return None
    clip = without_rows(
        grey[start : min(end, grey.shape[0]), y0:y1, x0:x1], 1, math.floor(y0 / scale),
        text_rows(texts, range(start, end), fps, height, cfg["text_pad_px"]), scale,
        2 * cfg["motion"]["min_quadrant_px"],
    )  # fmt: skip
    return camera_motion(clip, fps, grey.shape[2], cfg["motion"])


def describe(
    src: Path, template: dict[str, Any], cfg: dict[str, Any], cfg_mood: dict[str, Any],
    embedder: Embedder,
) -> dict[str, list[float]]:  # fmt: skip
    """Fill every slot's signature in `template` (in place); return the reference embeddings
    keyed `<slotId>_<start|mid|end>` (the JSON refers to them as `emb:ref/<key>`)."""
    info = ingest(src, MediaLimits.load())
    if not info.width or not info.height or not info.fps:
        raise SystemExit("reference has no usable video stream")
    width, height, fps = info.width, info.height, round(info.fps)
    layers = [la for la in template["layers"] if la["type"] == "video_region" and "slot" in la]
    sampling = [
        clip_sampling.span_for(la, layers, i, fps, width, height) for i, la in enumerate(layers)
    ]
    spans = [
        clip_sampling.clear_run(
            la, sp if rects is not None else free_span(la, layers, fps, width, height), fps
        )
        for la, (sp, rects) in zip(layers, sampling, strict=True)
    ]
    plans = [
        plan_crops(la, sp, fps, width, height, cfg, rects)
        for la, sp, (_, rects) in zip(layers, spans, sampling, strict=True)
    ]
    wants: dict[int, list[Rect]] = {}
    for crops, _ in plans:
        for f, r in crops:
            wants.setdefault(f, [])
            if r not in wants[f]:
                wants[f].append(r)
    pixels = crops_at(src, wants, width, height)
    grey = grey_proxy(src, width, height, cfg["proxy_width"])

    shot_names = list(cfg["prompts"]["shotType"])
    subject_names = list(cfg["prompts"]["subject"])
    shot_cls = class_embeddings(embedder, cfg["prompts"]["shotType"])
    subject_cls = class_embeddings(embedder, cfg["prompts"]["subject"])
    texts = [la for la in template["layers"] if la["type"] == "text"]
    images = [
        [
            without_rows(
                pixels[f][wants[f].index(r)], 0, r[1],
                text_rows(texts, range(f, f + 1), fps, height, cfg["text_pad_px"]), 1.0, 1,
            )
            for f, r in crops
        ]
        for crops, _ in plans
    ]  # fmt: skip
    for index, layer in enumerate(layers):
        turn = layer["geometry"].get("sourceTurn") or 0
        if turn:
            images[index] = [torch.rot90(img, turn // 90, (0, 1)) for img in images[index]]
    embeddings = frame_embeddings(embedder, images, cfg)
    vectors: dict[str, list[float]] = {}
    confidence: dict[str, list[float]] = {"shotType": [], "subject": []}
    for layer, span, (_, rects), (_, observable), shots, frame_embs in zip(
        layers, spans, sampling, plans, images, embeddings, strict=True
    ):
        slot_id = layer["slot"]["slotId"]
        if not frame_embs:
            layer["slot"]["signature"].pop("refFrames", None)
            template["warnings"].append({
                "code": "LOW_CONFIDENCE", "layerId": layer["id"],
                "message": "Slot footage does not have a visible crop for reference matching.",
            })  # fmt: skip
            continue
        for pos, emb in zip(POSITIONS, frame_embs, strict=True):
            vectors[f"{slot_id}_{pos}"] = [round(x, 6) for x in emb.tolist()]
        clip_emb = _unit(torch.stack(frame_embs).mean(0))
        shot, p_shot = zero_shot(clip_emb, shot_cls, shot_names, embedder.scale)
        subject, p_subject = zero_shot(clip_emb, subject_cls, subject_names, embedder.scale)
        if not observable or min(min(c.shape[:2]) for c in shots) < cfg["min_crop_px"]:
            p_shot = p_subject = 0.0  # a sliver of footage (or mostly text): the label is a guess
        confidence["shotType"].append(p_shot)
        confidence["subject"].append(p_subject)
        motion = clip_motion(layer, span, grey, texts, fps, width, height, cfg, rects)

        sig = layer["slot"]["signature"]
        sig["refFrames"] = [f"emb:ref/{slot_id}_{p}" for p in POSITIONS]
        sig["shotType"], sig["subject"] = shot, subject
        sig["motion"] = motion or {"type": "static", "speed": "slow"}
        sig["colorMood"] = mean_mood(shots, cfg_mood)
        weak = [n for n, p in (("shot type", p_shot), ("subject", p_subject))
                if p < cfg["min_confidence"]]  # fmt: skip
        if motion is None:
            weak.append("camera motion (too little footage visible to measure)")
        if weak:
            template["warnings"].append(
                {
                    "code": "LOW_CONFIDENCE",
                    "layerId": layer["id"],
                    "message": "Slot signature measured with low confidence: "
                    + ", ".join(weak)
                    + f" (label probabilities {p_shot:.2f} / {p_subject:.2f}). Review.",
                }
            )
    provenance = template.setdefault("provenance", {"createdBy": "analyzer"})
    provenance.setdefault("confidence", {}).update(
        {k: round(sum(v) / len(v), 4) for k, v in confidence.items() if v}
    )
    return vectors


def save_npz(path: Path, vectors: dict[str, list[float]]) -> None:
    """Embeddings as a NumPy .npz (one float32 vector per key), written with the standard
    library so no array package is needed; `numpy.load` reads it."""
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as z:
        for key, vec in vectors.items():
            header = f"{{'descr': '<f4', 'fortran_order': False, 'shape': ({len(vec)},), }}"
            pad = 64 - (10 + len(header) + 1) % 64
            head = (header + " " * pad + "\n").encode("latin1")
            body = struct.pack(f"<{len(vec)}f", *vec)
            z.writestr(
                f"{key}.npy", b"\x93NUMPY\x01\x00" + struct.pack("<H", len(head)) + head + body
            )
