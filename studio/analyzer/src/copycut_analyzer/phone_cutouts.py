"""The cut-out model for the phone (ADR 0009): EdgeTAM as three ONNX files and the loop over them.

    python -m copycut_analyzer.phone_cutouts export build/phone-models/cutouts
    python -m copycut_analyzer.phone_cutouts check build/phone-models/cutouts VIDEO \\
        --start 100 --count 24 --box 0.44 0.14 0.72 0.99
    python -m copycut_analyzer.phone_cutouts fixture build/cutouts-fixture VIDEO --box ...
    python -m copycut_analyzer.phone_cutouts compare build/cutouts-fixture PHONE_MASKS

transformers runs EdgeTAM through a session object that the phone does not have. Here the same
sums are three plain parts, tensors in and tensors out:

    enc    pixels (1, 3, 1024, 1024)                         -> f0, f1, f2 (the frame's features)
    first  f0, f1, f2, box (x1, y1, x2, y2 in 1024 px)       -> mask, pointer, memory, score
    track  f0, f1, f2, memories (m, 512, 64), slots (m),
           pointers (p, 256)                                 -> mask, pointer, memory, score

`mask` is 256 x 256 logits (over 0 is the subject), `pointer` and `memory` are what later frames
are given back, `score` is under 0 when the subject is not in the frame. `loop` is the whole of
the bookkeeping: which earlier frames each frame is given. The phone's loop must be this one.
`check` runs the original model and the exported files on the same frames and fails when their
mattes differ; `fixture` writes frames, the box and the original's masks for the app's debug
RenderActivity (apps/android/CLAUDE.md) and `compare` checks the masks it wrote. Weights stay
float32: stored in half precision like the looks model's, the files are half the size (46 MB
for 90) but an unsteady track drifts (agreement 0.83 at worst on a reference clip, against
1.00). Offline, local weights.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import onnx
import torch
from onnx import TensorProto, helper, numpy_helper

from .config import AnalyzerConfig

SIDE = 1024  # the frame as the model takes it
MEMORY_FRAMES = 6  # tracked frames a frame looks back on, besides the prompted one
POINTER_FRAMES = 15  # tracked frames whose pointers a frame is given, besides the prompted one
PROMPT_SLOT = 6  # the prompted frame's row in the model's table of time encodings
MIN_SHARED = 1024  # constants with fewer numbers stay where they are
MIN_AGREE = 0.98  # check: shared area of the two mattes over their joint area, every frame
PARTS = ("enc", "first", "track")
OUTPUTS = ["mask", "pointer", "memory", "score"]

Arrays = Sequence[np.ndarray]
Part = Callable[..., Arrays]


class _Enc(torch.nn.Module):
    def __init__(self, model: Any) -> None:
        super().__init__()
        self.m = model

    def forward(self, pixels: torch.Tensor) -> tuple[torch.Tensor, ...]:
        f0, f1, f2 = self.m.get_image_features(pixels, return_dict=True).fpn_hidden_states
        side = SIDE // 4
        return (
            f0.permute(1, 2, 0).reshape(1, 32, side, side),
            f1.permute(1, 2, 0).reshape(1, 64, side // 2, side // 2),
            f2,
        )


class _Decode(torch.nn.Module):
    position: torch.Tensor

    def __init__(self, model: Any, position: torch.Tensor) -> None:
        super().__init__()
        self.m = model
        self.register_buffer("position", position)

    def finish(self, f2: torch.Tensor, out: Any, prompted: bool) -> tuple[torch.Tensor, ...]:
        memory, _ = self.m._encode_new_memory(
            current_vision_feats=f2, pred_masks_high_res=out.high_res_masks,
            object_score_logits=out.object_score_logits, is_mask_from_pts=prompted,
        )  # fmt: skip
        return (
            out.pred_masks.reshape(256, 256), out.object_pointer.reshape(256),
            memory.reshape(512, 64), out.object_score_logits.reshape(1),
        )  # fmt: skip


class _First(_Decode):
    def forward(
        self, f0: torch.Tensor, f1: torch.Tensor, f2: torch.Tensor, box: torch.Tensor
    ) -> tuple[torch.Tensor, ...]:
        pix = (f2 + self.m.no_memory_embedding).permute(1, 2, 0).reshape(1, 256, 64, 64)
        corners = torch.tensor([[[2, 3]]], dtype=torch.int32)  # a box is its two corners
        out = self.m._single_frame_forward(
            input_points=box.reshape(1, 1, 2, 2), input_labels=corners,
            image_embeddings=[f0, f1, pix], multimask_output=False,
        )  # fmt: skip
        return self.finish(f2, out, True)


class _Track(_Decode):
    memory_position: torch.Tensor

    def __init__(self, model: Any, position: torch.Tensor, memory_position: torch.Tensor) -> None:
        super().__init__(model, position)
        self.register_buffer("memory_position", memory_position)

    def forward(
        self,
        f0: torch.Tensor,
        f1: torch.Tensor,
        f2: torch.Tensor,
        memories: torch.Tensor,
        slots: torch.Tensor,
        pointers: torch.Tensor,
    ) -> tuple[torch.Tensor, ...]:
        times = self.m.memory_temporal_positional_encoding.reshape(7, 1, 64)
        memory = memories.reshape(-1, 1, 64)
        where = (self.memory_position.unsqueeze(0) + times[slots]).reshape(-1, 1, 64)
        tokens = pointers.reshape(-1, 1, 4, 64).permute(0, 2, 1, 3).flatten(0, 1)
        flat = self.m.memory_attention(
            current_vision_features=f2, current_vision_position_embeddings=self.position,
            memory=torch.cat([memory, tokens], 0),
            # these weights give pointers no time encoding (checked in `parts`)
            memory_posision_embeddings=torch.cat([where, torch.zeros_like(tokens)], 0),
            num_object_pointer_tokens=tokens.shape[0], num_spatial_memory_tokens=memories.shape[0],
        )  # fmt: skip
        pix = flat.reshape(4096, 256).transpose(0, 1).reshape(1, 256, 64, 64)
        out = self.m._single_frame_forward(image_embeddings=[f0, f1, pix], multimask_output=True)
        return self.finish(f2, out, False)


def loop(enc: Part, first: Part, track: Part, pixels: np.ndarray, box: np.ndarray) -> np.ndarray:
    """Masks (n, 256, 256): the subject in `box` on frame 0, followed through n prepared frames."""
    masks: list[np.ndarray] = []
    memories: list[np.ndarray] = []
    pointers: list[np.ndarray] = []
    for t in range(len(pixels)):
        features = enc(pixels[t : t + 1])
        if t == 0:
            mask, pointer, memory, _ = first(*features, box)
        else:
            # the prompted frame, then the tracked frames before this one, oldest first
            back = [k for k in range(MEMORY_FRAMES, 0, -1) if t - k >= 1]
            slots = np.array([PROMPT_SLOT] + [k - 1 for k in back], np.int64)
            near = [k for k in range(1, POINTER_FRAMES + 1) if t - k >= 1]
            mask, pointer, memory, _ = track(
                *features,
                np.stack([memories[0]] + [memories[t - k] for k in back]),
                slots,
                np.stack([pointers[0]] + [pointers[t - k] for k in near]),
            )
        masks.append(mask)
        memories.append(memory)
        pointers.append(pointer)
    return np.stack(masks)


def agreement(a: np.ndarray, b: np.ndarray) -> float:
    """Shared area of two mattes over their joint area; two empty mattes agree."""
    joint = int((a | b).sum())
    return float((a & b).sum() / joint) if joint else 1.0


def model_dir(models: dict[str, Any]) -> Path:
    return Path(os.environ.get("COPYCUT_MODELS_DIR") or models["dir"]).expanduser() / "edgetam"


def parts(folder: Path) -> tuple[Any, dict[str, torch.nn.Module]]:
    from transformers import EdgeTamVideoModel

    model: Any = EdgeTamVideoModel.from_pretrained(folder, local_files_only=True)
    model.eval()
    config = model.config
    if config.enable_temporal_pos_encoding_for_object_pointers or config.num_maskmem != 7:
        raise ValueError("these EdgeTAM weights need a tracking step this export does not have")
    with torch.no_grad():
        blank = torch.zeros(1, 3, SIDE, SIDE)
        seen = model.get_image_features(blank, return_dict=True)
        position = seen.fpn_position_encoding[-1].clone()  # constants: the same for any frame
        f2 = seen.fpn_hidden_states[-1]
        high = torch.zeros(1, 1, SIDE, SIDE)
        _, memory_position = model._encode_new_memory(
            current_vision_feats=f2, pred_masks_high_res=high,
            object_score_logits=torch.ones(1, 1, 1), is_mask_from_pts=False,
        )  # fmt: skip
    memory_position = memory_position.reshape(512, 64).clone()
    return model, {
        "enc": _Enc(model),
        "first": _First(model, position),
        "track": _Track(model, position, memory_position),
    }


def _share_constants(path: Path) -> None:
    """Large constants written into the graph (the same tables, once per layer) become weights,
    one copy each."""
    model = onnx.load(str(path))
    kept, shared, seen = [], [], dict[str, str]()
    for node in model.graph.node:
        value = node.attribute[0].t if node.op_type == "Constant" else None
        if (
            value is None
            or value.data_type != TensorProto.FLOAT
            or np.prod(value.dims) < MIN_SHARED
        ):
            kept.append(node)
            continue
        array = numpy_helper.to_array(value)
        key = hashlib.sha256(array.tobytes()).hexdigest() + str(array.shape)
        if key not in seen:
            seen[key] = f"shared_{len(seen)}"
            model.graph.initializer.append(numpy_helper.from_array(array, seen[key]))
        shared.append(helper.make_node("Identity", [seen[key]], [node.output[0]]))
    del model.graph.node[:]
    model.graph.node.extend([*shared, *kept])
    onnx.save(model, str(path))


def export(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    _, made = parts(model_dir(AnalyzerConfig.load().models))
    with torch.no_grad():
        features = made["enc"](torch.zeros(1, 3, SIDE, SIDE))
        box = torch.tensor([256.0, 256.0, 768.0, 768.0])
        _, pointer, memory, _ = made["first"](*features, box)
        examples: dict[str, tuple[tuple[Any, ...], list[str], dict[str, dict[int, str]]]] = {
            "enc": ((torch.zeros(1, 3, SIDE, SIDE),), ["pixels"], {}),
            "first": ((*features, box), ["f0", "f1", "f2", "box"], {}),
            "track": (
                (
                    *features,
                    torch.stack([memory] * 3),
                    torch.tensor([6, 1, 0]),
                    torch.stack([pointer] * 2),
                ),
                ["f0", "f1", "f2", "memories", "slots", "pointers"],
                {"memories": {0: "m"}, "slots": {0: "m"}, "pointers": {0: "p"}},
            ),
        }
        for name in PARTS:
            args, inputs, dynamic = examples[name]
            path = out / f"{name}.onnx"
            torch.onnx.export(
                made[name], args, str(path), dynamo=False, opset_version=17, input_names=inputs,
                output_names=["f0", "f1", "f2"] if name == "enc" else OUTPUTS, dynamic_axes=dynamic,
            )  # fmt: skip
            _share_constants(path)
            onnx.checker.check_model(str(path))
            print(f"cut-out model, {name}: {path.stat().st_size / 2**20:.1f} MB")


def _frames(video: Path, start: int, count: int) -> np.ndarray:
    height, width = 360, 640  # any shape will do: the model squeezes the frame to its square
    raw = subprocess.check_output([
        "ffmpeg", "-v", "error", "-i", str(video),
        "-vf", f"select='between(n,{start},{start + count - 1})',scale={width}:{height}",
        "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ])  # fmt: skip
    return np.frombuffer(raw, np.uint8).reshape(-1, height, width, 3)


def _original(
    video: Path, start: int, count: int, box: list[float]
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The original model's masks, the frames as it took them, the box in the model's pixels."""
    from transformers import Sam2VideoProcessor

    weights = model_dir(AnalyzerConfig.load().models)
    model, _ = parts(weights)
    processor: Any = Sam2VideoProcessor.from_pretrained(weights, local_files_only=True)
    frames = _frames(video, start, count)
    height, width = frames.shape[1:3]
    asked = [box[0] * width, box[1] * height, box[2] * width, box[3] * height]
    with torch.inference_mode():
        session = processor.init_video_session(
            video=list(frames), inference_device="cpu", video_storage_device="cpu",
            inference_state_device="cpu", processing_device="cpu", dtype=torch.float32,
        )  # fmt: skip
        processor.add_inputs_to_inference_session(
            inference_session=session, frame_idx=0, obj_ids=[1], input_boxes=[[asked]]
        )
        steps = model.propagate_in_video_iterator(session, start_frame_idx=0)
        want = torch.stack([s.pred_masks for s in steps]).reshape(-1, 256, 256).numpy()
        pixels = torch.stack([session.get_frame(i) for i in range(len(frames))]).numpy()
    return want, pixels, (np.array(box, np.float32) * SIDE).astype(np.float32)


def _report(want: np.ndarray, got: np.ndarray) -> bool:
    agree = [agreement(a > 0, b > 0) for a, b in zip(want, got, strict=True)]
    ok = min(agree) >= MIN_AGREE
    print(
        f"{'ok' if ok else 'FAIL'}: {len(agree)} frames, matte agreement mean "
        f"{sum(agree) / len(agree):.4f} min {min(agree):.4f}, subject on "
        f"{float((want > 0).mean()):.3f} of the frame, largest logit difference "
        f"{float(np.abs(want - got).max()):.3f}"
    )
    return ok


def check(folder: Path, video: Path, start: int, count: int, box: list[float]) -> bool:
    import onnxruntime

    want, pixels, corners = _original(video, start, count, box)

    def part(name: str) -> Part:
        run = onnxruntime.InferenceSession(
            str(folder / f"{name}.onnx"), providers=["CPUExecutionProvider"]
        )
        names = [i.name for i in run.get_inputs()]

        def call(*arrays: np.ndarray) -> Arrays:
            out: Arrays = run.run(None, dict(zip(names, arrays, strict=True)))
            return out

        return call

    return _report(want, loop(part("enc"), part("first"), part("track"), pixels, corners))


def fixture(out: Path, video: Path, start: int, count: int, box: list[float]) -> None:
    """For the app's debug run: frames as the model takes them, the box, the original's masks."""
    want, pixels, corners = _original(video, start, count, box)
    out.mkdir(parents=True, exist_ok=True)
    (out / "pixels.f32").write_bytes(pixels.astype("<f4").tobytes())
    (out / "box.f32").write_bytes(corners.astype("<f4").tobytes())
    (out / "masks.f32").write_bytes(want.astype("<f4").tobytes())
    print(f"fixture: {len(want)} frames")


def compare(folder: Path, phone: Path) -> bool:
    def read(path: Path) -> np.ndarray:
        return np.frombuffer(path.read_bytes(), "<f4").reshape(-1, 256, 256)

    want, got = read(folder / "masks.f32"), read(phone)
    if want.shape != got.shape:
        print(f"FAIL: {len(got)} masks, expected {len(want)}")
        return False
    return _report(want, got)


def main() -> None:
    ap = argparse.ArgumentParser(description="The phone's cut-out model and its checks.")
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("export").add_argument("out", type=Path)
    for name in ("check", "fixture"):
        clip = sub.add_parser(name)
        clip.add_argument("folder", type=Path)
        clip.add_argument("video", type=Path)
        clip.add_argument("--start", type=int, default=0, help="first frame")
        clip.add_argument("--count", type=int, default=24, help="frames to follow the subject")
        clip.add_argument("--box", type=float, nargs=4, required=True, help="x1 y1 x2 y2, 0-1")
    cp = sub.add_parser("compare")
    cp.add_argument("folder", type=Path)
    cp.add_argument("phone", type=Path)
    args = ap.parse_args()
    if args.command == "export":
        export(args.out)
    elif args.command == "fixture":
        fixture(args.folder, args.video, args.start, args.count, args.box)
    elif args.command == "compare":
        ok = compare(args.folder, args.phone)
        raise SystemExit(0 if ok else 1)
    elif not check(args.folder, args.video, args.start, args.count, args.box):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
