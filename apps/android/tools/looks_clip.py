"""The phone's own frame preparation for the looks model, against the desktop's (ADR 0006 gate 1).

    python apps/android/tools/looks_clip.py prepare build/looks-clips VIDEO...
    python apps/android/tools/looks_clip.py check build/looks-clips

`prepare` copies the videos in as `clip_NN.mp4` and adds two made from the first: one stored
sideways with a rotation flag (how a phone stores a portrait video) and one 4:3 at 29.97 fps.
Put them with `looks.onnx` in the debug renderer's `render/` folder, start RenderActivity with
`--ez looksClips true` (apps/android/CLAUDE.md) and pull back each `clip_NN.looks.f32` and
`clip_NN.frames.rgb`. `check` builds the same clips' looks the way a profile does (one decode,
`content.embed_frames`) and compares: as many samples, every vector at least 0.98 alike. The
shrunk frames are compared too, which tells a wrong frame from a different shrink or colour.
Prints counts and numbers only.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
from pathlib import Path

import torch

from copycut_footage.config import MatchConfig
from copycut_footage.content import Siglip, embed_frames, embed_size, frames_from_raw, model_dir
from copycut_footage.features import decode
from copycut_media.limits import MediaLimits
from copycut_media.probe import probe

MIN_COSINE = 0.98  # ADR 0006 gate 1, per frame
DIM = 768


def prepare(out: Path, videos: list[Path]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for i, video in enumerate(videos):
        shutil.copyfile(video, out / f"clip_{i + 1:02d}.mp4")
    n = len(videos)
    subprocess.run([
        "ffmpeg", "-v", "error", "-y", "-display_rotation:v:0", "90", "-i", str(videos[0]),
        "-t", "6", "-c", "copy", "-an", str(out / f"clip_{n + 1:02d}.mp4"),
    ], check=True)  # fmt: skip
    subprocess.run([
        "ffmpeg", "-v", "error", "-y", "-i", str(videos[0]), "-t", "6", "-an",
        "-vf", "crop=ih*4/3:ih,fps=30000/1001", "-c:v", "libx264", "-crf", "18",
        "-pix_fmt", "yuv420p", str(out / f"clip_{n + 2:02d}.mp4"),
    ], check=True)  # fmt: skip
    print(f"prepared {n + 2} clips")


def check(folder: Path) -> bool:
    cfg = MatchConfig.load()
    embedder = Siglip(model_dir(cfg.models_dir))
    ok = True
    for clip in sorted(folder.glob("clip_*.mp4")):
        facts = probe(clip, MediaLimits.load())
        if not (facts.width and facts.height):
            raise SystemExit("a clip has no video")
        w, h = embed_size(facts.width, facts.height, cfg.embed_height)
        raw = decode(clip, cfg.fps, cfg.proxy_width, (cfg.embed_fps, w, h), cfg.hwaccel).rgb
        frames = frames_from_raw(raw, w, h, cfg.embed_fps)
        today = torch.stack(
            [v for _, v in embed_frames(embedder, frames, cfg.tile_max_aspect, cfg.max_tiles)]
        )
        phone_file = clip.with_suffix(".looks.f32")
        got = torch.frombuffer(bytearray(phone_file.read_bytes()), dtype=torch.float32).view(
            -1, DIM
        )
        line = f"{clip.stem}: {w}x{h}, {len(today)} samples, phone {len(got)}"
        shrunk = clip.with_suffix(".frames.rgb")
        n = min(len(today), len(got))
        if shrunk.is_file() and n:
            theirs = torch.frombuffer(bytearray(shrunk.read_bytes()), dtype=torch.uint8)
            theirs = theirs.view(-1, h, w, 3)[:n].float()
            ours = torch.stack([f for _, f in frames[:n]]).float()
            per_frame = (theirs - ours).abs().mean(dim=(1, 2, 3))
            line += f"; shrunk frames differ by {float(per_frame.mean()):.2f} levels"
            line += f" (worst frame {float(per_frame.max()):.2f})"
        if n:
            cosine = (today[:n] * got[:n]).sum(dim=1)
            line += f"; cosine mean {float(cosine.mean()):.4f} min {float(cosine.min()):.4f}"
            ok = ok and bool(cosine.min() >= MIN_COSINE)
        ok = ok and len(today) == len(got)
        print(line)
    print("ok" if ok else "FAIL")
    return ok


def main() -> None:
    ap = argparse.ArgumentParser(description="The phone's looks of whole clips vs the desktop's.")
    sub = ap.add_subparsers(dest="command", required=True)
    pr = sub.add_parser("prepare")
    pr.add_argument("out", type=Path)
    pr.add_argument("videos", type=Path, nargs="+")
    sub.add_parser("check").add_argument("folder", type=Path)
    args = ap.parse_args()
    if args.command == "prepare":
        prepare(args.out, args.videos)
    else:
        raise SystemExit(0 if check(args.folder) else 1)


if __name__ == "__main__":
    main()
