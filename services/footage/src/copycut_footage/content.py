"""What the footage shows vs what the slot showed in the reference (CLAUDE.md §5.2 step 4:
"visual similarity to reference, start↔start, end↔end").

The template's reference frames are SigLIP 2 embeddings of the start/mid/end crops of every
slot (`emb:ref/<slotId>_<pos>`, made by `copycut_analyzer.embed_template`). The user's footage
is embedded with the SAME pinned weights at `embed_fps`; a window's similarity is the cosine
between its start/mid/end frames and the slot's, mapped to 0-1.

Embeddings of user footage are kept in the clip's profile (profile.py, ADR 0004): derived
user data, deleted after the retention window, never logged.
The model loads offline from local weights; nothing here touches the network.
"""

from __future__ import annotations

import math
import os
import struct
import zipfile
from bisect import bisect_left
from collections.abc import Sequence
from pathlib import Path

import torch

POSITIONS = ("start", "mid", "end")
Vectors = dict[str, torch.Tensor]  # "<slotId>_<pos>" → unit vector
FrameEmbs = list[tuple[int, torch.Tensor]]  # (t_ms, unit vector), sorted by time


def read_npz(path: Path) -> Vectors:
    """The float32 vectors of an .npz written by the analyzer's `save_npz` (standard library)."""
    out: Vectors = {}
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            raw = z.read(name)
            head_len = struct.unpack("<H", raw[8:10])[0]
            body = raw[10 + head_len :]
            vec = torch.tensor(struct.unpack(f"<{len(body) // 4}f", body))
            out[name.removesuffix(".npy")] = _unit(vec)
    return out


def _unit(x: torch.Tensor) -> torch.Tensor:
    out: torch.Tensor = x / x.norm(dim=-1, keepdim=True).clamp_min(1e-12)
    return out


def tiles(img: torch.Tensor, max_aspect: float, max_tiles: int) -> list[torch.Tensor]:
    """A long image as near-square tiles along its long side. MUST match `tiles` in
    services/analyzer/signatures.py: the reference crops were embedded the same way."""
    h, w = img.shape[0], img.shape[1]
    long, short = max(h, w), max(1, min(h, w))
    k = min(max_tiles, max(1, math.ceil(long / short / max_aspect)))
    side = long / k
    out = []
    for i in range(k):
        a, b = round(i * side), round((i + 1) * side)
        out.append(img[a:b] if h >= w else img[:, a:b])
    return out


class Siglip:
    """SigLIP 2 image embeddings from local weights (offline flags set before the import)."""

    def __init__(self, model_dir: Path) -> None:
        if not (model_dir / "model.safetensors").is_file():
            raise SystemExit("matcher: SigLIP 2 weights missing; run `make models` once")
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        import transformers  # network-capable: imported only once offline is forced

        transformers.logging.set_verbosity_error()  # type: ignore[no-untyped-call]
        transformers.utils.logging.disable_progress_bar()  # type: ignore[no-untyped-call]
        torch.manual_seed(0)
        self.device = "mps" if torch.backends.mps.is_available() else "cpu"
        self.dtype = torch.float16 if self.device == "mps" else torch.float32
        model = transformers.AutoModel.from_pretrained(model_dir, local_files_only=True)
        self.model = model.eval().to(self.device, self.dtype)
        self.processor = transformers.AutoProcessor.from_pretrained(  # type: ignore[no-untyped-call]
            model_dir, local_files_only=True
        )

    @torch.no_grad()
    def images(self, crops: Sequence[torch.Tensor]) -> torch.Tensor:
        out = []
        for i in range(0, len(crops), 64):
            batch = [c.permute(2, 0, 1).contiguous() for c in crops[i : i + 64]]
            pixels = self.processor(images=batch, return_tensors="pt")["pixel_values"]
            feats = self.model.get_image_features(pixel_values=pixels.to(self.device, self.dtype))
            out.append(_unit(feats.pooler_output.float().cpu()))
        return torch.cat(out) if out else torch.zeros(0, 1)


def model_dir(models_dir: str) -> Path:
    return Path(os.environ.get("COPYCUT_MODELS_DIR") or models_dir).expanduser() / "siglip2"


def embed_size(width: int, height: int, target_height: int) -> tuple[int, int]:
    """Embedding frame size for upright `width` x `height` footage: `target_height` tall,
    aspect kept, even width."""
    return max(2, round(width * target_height / height / 2) * 2), target_height


def frames_from_raw(
    raw: bytes, width: int, height: int, fps: float
) -> list[tuple[int, torch.Tensor]]:
    """RGB frames decoded at `fps` (features.decode) as (t_ms, HxWx3 uint8)."""
    size = width * height * 3
    return [
        (round(i * 1000 / fps), torch.frombuffer(bytearray(raw[i * size : (i + 1) * size]),
                                                 dtype=torch.uint8).view(height, width, 3))
        for i in range(len(raw) // size)
    ]  # fmt: skip


def embed_frames(
    embedder: Siglip, frames: list[tuple[int, torch.Tensor]], max_aspect: float, max_tiles: int
) -> FrameEmbs:
    """One unit vector per frame: the mean of its tiles' embeddings (as the reference crops)."""
    cut = [tiles(img, max_aspect, max_tiles) for _, img in frames]
    flat = embedder.images([t for parts in cut for t in parts])
    out: FrameEmbs = []
    i = 0
    for (t_ms, _), parts in zip(frames, cut, strict=True):
        out.append((t_ms, _unit(flat[i : i + len(parts)].mean(0))))
        i += len(parts)
    return out


def _nearest(embs: FrameEmbs, t_ms: int) -> torch.Tensor:
    times = [t for t, _ in embs]
    i = min(bisect_left(times, t_ms), len(embs) - 1)
    j = max(i - 1, 0)
    return embs[i][1] if abs(embs[i][0] - t_ms) <= abs(embs[j][0] - t_ms) else embs[j][1]


def similarity(
    embs: FrameEmbs, in_ms: int, out_ms: int, refs: Sequence[torch.Tensor], low: float, high: float
) -> float:
    """0-1: mean cosine of the window's start/mid/end frames with the slot's, ramped between
    `low` (unrelated) and `high` (same kind of shot)."""
    if not embs:
        return 0.0
    moments = (in_ms, (in_ms + out_ms) // 2, max(in_ms, out_ms - 1))
    cos = sum(float(_nearest(embs, t) @ r) for t, r in zip(moments, refs, strict=True)) / 3
    return min(1.0, max(0.0, (cos - low) / (high - low)))


def slot_refs(vectors: Vectors, slot_id: str) -> list[torch.Tensor] | None:
    keys = [f"{slot_id}_{p}" for p in POSITIONS]
    return [vectors[k] for k in keys] if all(k in vectors for k in keys) else None
