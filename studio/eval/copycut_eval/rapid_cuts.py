"""Run a frame-verified flash and short-insert benchmark against the current analyzer."""

import argparse
import json
import subprocess as sp
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from unittest.mock import patch

import numpy as np

from copycut_analyzer import cuts, effects, grid, insets, layout, run, smears, spurious
from copycut_analyzer.config import AnalyzerConfig
from copycut_eval.cuts import score_cuts

W, H, N = 360, 640, 60
CASES = {
    "plain": ([], []),
    "cut": ([30], []),
    "flash": ([], [30]),
    "flash-cut": ([30], [30]),
    "insert": ([30, 33], []),
}


def decode(path: Path, vf: str | None = None) -> np.ndarray:
    args = ["ffmpeg", "-v", "error", "-i", str(path)]
    if vf:
        args += ["-vf", vf, "-frames:v", str(N)]
    raw = sp.check_output([*args, "-pix_fmt", "yuv420p", "-f", "rawvideo", "pipe:1"])
    ans = np.frombuffer(raw, np.uint8).reshape(-1, W * H * 3 // 2)
    if len(ans) != N:
        raise ValueError("expected exactly 60 decoded frames")
    return ans


def fixture(a: np.ndarray, b: np.ndarray, kind: str) -> np.ndarray:
    f = a.copy()
    if kind in ("cut", "flash-cut"):
        f[30:] = b[:30]
    if kind == "insert":
        f[30:33] = b[:3]
    if "flash" in kind:
        f[30, : W * H] = np.rint(0.14 * f[30, : W * H] + 0.86 * 235).astype(np.uint8)
        f[30, W * H :] = np.rint(0.14 * f[30, W * H :] + 0.86 * 128).astype(np.uint8)
    return f


def generate(out: Path, pairs: dict[str, tuple[Path, Path]]) -> dict[str, dict[str, list[int]]]:
    manifest = {}
    for key, (p, q) in pairs.items():
        a, b = (
            decode(
                f, "fps=30,scale=360:640:force_original_aspect_ratio=increase,crop=360:640,setsar=1"
            )
            for f in (p, q)
        )
        if float(np.abs(a[30, : W * H].astype(float) - b[0, : W * H]).mean()) <= 18:
            raise ValueError(f"pair {key} is not visually distinct enough for this benchmark")
        for kind, (truth, flash) in CASES.items():
            path = out / f"{key}-{kind}.mp4"
            frames = fixture(a, b, kind)
            sp.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-y",
                    "-f",
                    "rawvideo",
                    "-pixel_format",
                    "yuv420p",
                    "-video_size",
                    "360x640",
                    "-framerate",
                    "30",
                    "-i",
                    "pipe:0",
                    "-c:v",
                    "libx264",
                    "-qp",
                    "0",
                    str(path),
                ],
                input=frames.tobytes(),
                check=True,
            )
            if not np.array_equal(frames, decode(path)):
                raise ValueError(f"decoded fixture did not match the authored frames: {key}-{kind}")
            manifest[path.name] = {"cuts": truth, "flashes": flash}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2))
    return manifest


def cut_starts(template: dict[str, Any]) -> list[int]:
    return sorted(
        {
            round(layer["startMs"] * 30 / 1000)
            for layer in template["layers"]
            if layer["type"] == "video_region" and layer["startMs"] > 0 and "cutout" not in layer
        }
    )


def recorder(
    trace: dict[str, Any],
    obj: object,
    fn: str,
    transform: Callable[[Any], Any] = lambda x: x,
    *,
    layer_arg: int | None = None,
) -> Any:
    original = getattr(obj, fn)

    def wrapped(*args: Any, **kwargs: Any) -> Any:
        result = original(*args, **kwargs)
        trace[fn] = cut_starts(args[layer_arg]) if layer_arg is not None else transform(result)
        return result

    return patch.object(obj, fn, wrapped)


def replay(out: Path, manifest: dict[str, dict[str, list[int]]]) -> Iterator[dict[str, Any]]:
    cfg = AnalyzerConfig.load()
    for name, truth in manifest.items():
        trace: dict[str, Any] = {}

        with (
            recorder(trace, cuts, "full_cuts"),
            recorder(trace, cuts, "recovered_cuts"),
            recorder(trace, spurious, "motion_not_cuts"),
            recorder(trace, effects, "white_flashes", lambda v: [x.start for x in v]),
            recorder(trace, effects, "drop_flash_cuts"),
            recorder(trace, effects, "settled_cuts"),
            recorder(trace, spurious, "no_single_frames", lambda v: v[0]),
            recorder(trace, run, "build_template", cut_starts),
            recorder(trace, layout, "narrow_insets", layer_arg=0),
            recorder(trace, grid, "apply_grid", layer_arg=0),
            recorder(trace, insets, "apply_insets", layer_arg=0),
            recorder(trace, smears, "add_transitions", layer_arg=0),
            recorder(trace, run, "apply_reference_layout", layer_arg=1),
        ):
            template = run.analyze(out / name, "rapid_cut_eval", cfg)
        final = cut_starts(template)
        flashes = sorted(
            {
                round(x["startMs"] * 30 / 1000)
                for x in template["layers"]
                if x["type"] == "shape" and x["id"].startswith(("flash_", "bandflash_"))
            }
        )
        score = score_cuts(truth["cuts"], final)
        yield dict(
            case=name,
            truth=truth,
            trace=trace,
            finalCuts=final,
            finalFlashes=flashes,
            hits=score.hits,
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pair-a", type=Path, nargs=2, required=True)
    parser.add_argument("--pair-b", type=Path, nargs=2, required=True)
    parser.add_argument("--out", type=Path, required=True, help="new report directory")
    args = parser.parse_args()
    a, b = args.pair_a
    c, d = args.pair_b
    args.out.mkdir(parents=True, exist_ok=False)
    manifest = generate(args.out, {"a": (a, b), "b": (c, d)})
    with (args.out / "results.jsonl").open("w") as result:
        for row in replay(args.out, manifest):
            print(json.dumps(row), file=result, flush=True)


if __name__ == "__main__":
    main()
