"""What the footage shows (ADR 0004): Florence-2 base (MIT, the analyzer's pinned weights, loaded
offline) gives each sampled frame a short caption and labelled object boxes. Stored raw in the
clip's profile; turning labels into slot facts (subject kind, place, size) happens at match time,
so that mapping can change without re-analysing anything.

People are boxes labelled by the model ("person", "man", …) and nothing else: no face crops,
no face embeddings, no identity (root CLAUDE.md §10).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import torch


@dataclass(frozen=True, slots=True)
class Box:
    label: str  # the model's own word: "person", "car", "mountain", …
    x0: float  # relative to the frame, 0-1
    y0: float
    x1: float
    y1: float


@dataclass(frozen=True, slots=True)
class Description:
    t_ms: int
    caption: str
    boxes: list[Box]


class Florence:
    """Florence-2 from local weights; offline flags are set before transformers is imported."""

    def __init__(self, model_dir: Path, num_beams: int) -> None:
        if not (model_dir / "model.safetensors").is_file():
            raise SystemExit("matcher: Florence-2 weights missing; run `make models` once")
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        import transformers  # network-capable: imported only once offline is forced

        transformers.logging.set_verbosity_error()  # type: ignore[no-untyped-call]
        transformers.utils.logging.disable_progress_bar()  # type: ignore[no-untyped-call]
        torch.manual_seed(0)
        self.device = "mps" if torch.backends.mps.is_available() else "cpu"
        self.dtype = torch.float16 if self.device == "mps" else torch.float32
        model = transformers.Florence2ForConditionalGeneration.from_pretrained(
            model_dir, local_files_only=True, dtype=self.dtype
        )
        self.model = model.eval().to(self.device)  # type: ignore[no-untyped-call]
        self.processor = transformers.AutoProcessor.from_pretrained(  # type: ignore[no-untyped-call]
            model_dir, local_files_only=True
        )
        self.num_beams = num_beams

    @torch.no_grad()
    def _run(self, task: str, rgb: torch.Tensor) -> object:
        raw_inputs = self.processor(text=task, images=rgb.permute(2, 0, 1), return_tensors="pt")
        inputs = {
            k: v.to(self.device, self.dtype) if v.dtype.is_floating_point else v.to(self.device)
            for k, v in raw_inputs.items()
        }
        ids = self.model.generate(
            **inputs, max_new_tokens=128, num_beams=self.num_beams, do_sample=False
        )
        raw = self.processor.batch_decode(ids, skip_special_tokens=False)[0]
        h, w = rgb.shape[:2]
        return self.processor.post_process_generation(raw, task=task, image_size=(w, h))[task]

    def describe(self, t_ms: int, rgb: torch.Tensor) -> Description:
        """Caption + labelled boxes of one (h, w, 3) uint8 frame."""
        caption = str(self._run("<CAPTION>", rgb)).strip()
        found = self._run("<OD>", rgb)
        assert isinstance(found, dict)  # noqa: S101 - the processor's documented output
        h, w = rgb.shape[:2]
        boxes = [
            Box(str(label), max(0.0, b[0] / w), max(0.0, b[1] / h),
                min(1.0, b[2] / w), min(1.0, b[3] / h))
            for label, b in zip(found["labels"], found["bboxes"], strict=True)
        ]  # fmt: skip
        return Description(t_ms, caption, boxes)


def model_dir(models_dir: str) -> Path:
    return Path(os.environ.get("COPYCUT_MODELS_DIR") or models_dir).expanduser() / "florence2"
