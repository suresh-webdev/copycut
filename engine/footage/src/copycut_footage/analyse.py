"""Analyse ONE clip into its profile (ADR 0004/0005): the server job behind "the phone uploads a
proxy, gets the profile back". The server keeps nothing: the caller deletes `--out` once the
phone has the result.

    python -m copycut_footage.analyse --video FILE --out DIR

Writes `DIR/<sha256>/` (profile.py format) and prints only the content key. The file passes
`copycut_media.probe` (untrusted media: container, codec, size and duration limits) first.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from copycut_media import MediaLimits, MediaRejected, probe

from .config import MatchConfig
from .match import Models, build_profile
from .profile import digest


def main() -> None:
    ap = argparse.ArgumentParser(description="Analyse one video into its footage profile.")
    ap.add_argument("--video", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True, help="profile folder (created)")
    args = ap.parse_args()
    try:
        info = probe(args.video, MediaLimits.load())
    except MediaRejected as rejected:
        raise SystemExit(f"rejected: {rejected.code}") from None
    if info.kind != "video" or not info.width or not info.height:
        raise SystemExit("rejected: NOT_VIDEO")
    cfg = MatchConfig.load()
    args.out.mkdir(parents=True, exist_ok=True)
    build_profile(args.video, info.width, info.height, cfg, args.out, Models(cfg))
    print(digest(args.video))


if __name__ == "__main__":
    main()
