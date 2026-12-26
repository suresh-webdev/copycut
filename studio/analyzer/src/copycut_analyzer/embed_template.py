"""Reference-frame embeddings for an EXISTING template (e.g. a hand-made one).

    python -m copycut_analyzer.embed_template --template T.json --reel REF.mp4 --out E.npz

Runs the analyzer's slot-signature measurement on a copy of the template and keeps the
embeddings from visible start/mid/end crops. The footage matcher compares user footage with
them (`emb:ref/<slotId>_<start|mid|end>`). Offline, local weights.
"""

from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
from typing import Any

from . import signatures
from .config import AnalyzerConfig
from .ingest import reference_for_analysis


def with_linked(
    template: dict[str, Any], vectors: dict[str, list[float]]
) -> dict[str, list[float]]:
    """A shot that is never on screen itself (the hidden source of a cut-out, under other
    layers for all its time) has no picture in the reference. Linked to another shot's clip
    (`sameClipAs`), it takes that shot's vectors: its footage is that clip (v23's opener,
    returning as a cut-out over the closing panels)."""
    out = dict(vectors)
    for layer in template["layers"]:
        slot = layer.get("slot", {}) if layer["type"] == "video_region" else {}
        first = slot.get("sameClipAs")
        if first and not any(f"{slot['slotId']}_{p}" in vectors for p in signatures.POSITIONS):
            for p in signatures.POSITIONS:
                if f"{first}_{p}" in vectors:
                    out[f"{slot['slotId']}_{p}"] = vectors[f"{first}_{p}"]
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description="Reference embeddings for an existing template.")
    ap.add_argument("--template", type=Path, required=True)
    ap.add_argument("--reel", type=Path, required=True, help="the template's reference Reel")
    ap.add_argument("--out", type=Path, required=True, help=".npz to write")
    args = ap.parse_args()
    cfg = AnalyzerConfig.load()
    scratch = copy.deepcopy(json.loads(args.template.read_text("utf-8")))
    scratch.setdefault("warnings", [])
    embedder = signatures.Siglip(signatures.model_dir(cfg.models))
    with reference_for_analysis(args.reel, cfg.ingest["max_drift_frames"]) as reference:
        vectors = signatures.describe(reference, scratch, cfg.signatures, cfg.mood, embedder)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    vectors = with_linked(scratch, vectors)
    signatures.save_npz(args.out, vectors)
    print(f"embeddings: {len(vectors)} vectors")


if __name__ == "__main__":
    main()
