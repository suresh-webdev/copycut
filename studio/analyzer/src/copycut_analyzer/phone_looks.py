"""The looks model for the phone (ADR 0006): SigLIP 2's image tower alone, as one ONNX file.

    python -m copycut_analyzer.phone_looks export build/phone-models/looks.onnx
    python -m copycut_analyzer.phone_looks fixture build/looks-fixture VIDEO...
    python -m copycut_analyzer.phone_looks check build/looks-fixture PHONE_VECTORS

`export` writes the tower with its weights STORED in half precision and turned back to float32
as the model loads, so the file is half the size and the sums run in full precision (a phone
that runs half-precision sums itself drifts: cosine 0.9935 at worst on the emulator, against
1.0000 this way). The vector comes out unit length. 8-bit weights change the vectors too much
(ADR 0006 results). `fixture` writes
frames exactly as the model takes them (`pixels.f32`: n x 3 x 224 x 224 float32) and today's
vectors for them (`today.f32`: n x 768). The app's debug RenderActivity runs the model on the
pixels (apps/android/CLAUDE.md); `check` compares what it wrote. Offline, local weights.
"""

from __future__ import annotations

import argparse
import subprocess
from pathlib import Path

import numpy as np
import onnx
import torch
from onnx import TensorProto, helper, numpy_helper

from . import signatures
from .config import AnalyzerConfig

SIDE, DIM = 224, 768
FRAMES_PER_VIDEO = 4
MIN_COSINE = 0.98  # ADR 0006 gate 1, per frame
MIN_HALVED = 1024  # weights with fewer numbers stay float32: nothing to save


class _Tower(torch.nn.Module):
    def __init__(self, model: torch.nn.Module) -> None:
        super().__init__()
        self.model = model

    def forward(self, pixel_values: torch.Tensor) -> torch.Tensor:
        out = self.model.get_image_features(pixel_values=pixel_values)  # type: ignore[operator]
        vector: torch.Tensor = out.pooler_output
        unit: torch.Tensor = vector / vector.norm(dim=-1, keepdim=True).clamp_min(1e-12)
        return unit


def export(embedder: signatures.Siglip, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    tower = _Tower(embedder.model.to("cpu", torch.float32)).eval()
    with torch.no_grad():
        torch.onnx.export(
            tower, (torch.zeros(1, 3, SIDE, SIDE),), str(out), dynamo=False, opset_version=17,
            input_names=["pixel_values"], output_names=["vector"],
            dynamic_axes={"pixel_values": {0: "n"}, "vector": {0: "n"}},
        )  # fmt: skip
    model = onnx.load(str(out))
    casts = []
    for weight in model.graph.initializer:
        if weight.data_type == TensorProto.FLOAT and int(np.prod(weight.dims)) >= MIN_HALVED:
            name = weight.name
            half = numpy_helper.to_array(weight).astype(np.float16)
            weight.CopyFrom(numpy_helper.from_array(half, f"{name}_half"))
            casts.append(helper.make_node("Cast", [f"{name}_half"], [name], to=TensorProto.FLOAT))
    nodes = [*casts, *model.graph.node]
    del model.graph.node[:]
    model.graph.node.extend(nodes)
    onnx.save(model, str(out))
    onnx.checker.check_model(str(out))
    print(f"looks model: {out.stat().st_size // 2**20} MB")


def fixture(embedder: signatures.Siglip, out: Path, videos: list[Path]) -> None:
    frames = []
    size = SIDE * SIDE * 3
    for video in videos:
        # squeezed to the model's square, as its processor would do
        raw = subprocess.check_output([
            "ffmpeg", "-v", "error", "-i", str(video), "-vf", f"fps=1/3,scale={SIDE}:{SIDE}",
            "-frames:v", str(FRAMES_PER_VIDEO), "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ])  # fmt: skip
        frames += [
            torch.frombuffer(bytearray(raw[i * size : (i + 1) * size]), dtype=torch.uint8)
            .view(SIDE, SIDE, 3)
            for i in range(len(raw) // size)
        ]  # fmt: skip
    batch = [f.permute(2, 0, 1).contiguous() for f in frames]
    pixels = embedder.processor(images=batch, return_tensors="pt")["pixel_values"]
    out.mkdir(parents=True, exist_ok=True)
    (out / "pixels.f32").write_bytes(pixels.float().numpy().astype("<f4").tobytes())
    (out / "today.f32").write_bytes(embedder.images(frames).numpy().astype("<f4").tobytes())
    print(f"fixture: {len(frames)} frames")


def check(folder: Path, phone: Path) -> bool:
    def read(path: Path) -> torch.Tensor:
        return torch.frombuffer(bytearray(path.read_bytes()), dtype=torch.float32).view(-1, DIM)

    today, got = read(folder / "today.f32"), read(phone)
    if today.shape != got.shape:
        print(f"FAIL: {got.shape[0]} vectors, expected {today.shape[0]}")
        return False
    cosine = (today * got).sum(dim=1) / got.norm(dim=1).clamp_min(1e-12)
    shift = float(((got @ got.T) - (today @ today.T)).abs().max())
    ok = bool(cosine.min() >= MIN_COSINE)
    print(
        f"{'ok' if ok else 'FAIL'}: {len(cosine)} frames, cosine vs today mean "
        f"{float(cosine.mean()):.4f} min {float(cosine.min()):.4f}, largest change in a "
        f"frame-to-frame likeness {shift:.4f}"
    )
    return ok


def main() -> None:
    ap = argparse.ArgumentParser(description="The phone's looks model and its check.")
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("export").add_argument("out", type=Path)
    fx = sub.add_parser("fixture")
    fx.add_argument("out", type=Path)
    fx.add_argument("videos", type=Path, nargs="+")
    ck = sub.add_parser("check")
    ck.add_argument("folder", type=Path)
    ck.add_argument("phone", type=Path)
    args = ap.parse_args()
    if args.command == "check":
        raise SystemExit(0 if check(args.folder, args.phone) else 1)
    embedder = signatures.Siglip(signatures.model_dir(AnalyzerConfig.load().models))
    if args.command == "export":
        export(embedder, args.out)
    else:
        fixture(embedder, args.out, args.videos)


if __name__ == "__main__":
    main()
