"""Reference-frame embeddings for an EXISTING template (e.g. a hand-made one).

    python -m copycut_analyzer.embed_template --template T.json --reel REF.mp4 --out E.npz

Runs the same slot-signature measurement as the analyzer (signatures.describe: SigLIP 2 on the
start/mid/end crops inside each slot's visible rectangle) on a COPY of the template, so the
template's hand labels stay untouched, and keeps only the embeddings. The footage matcher
compares user footage with them (`emb:ref/<slotId>_<start|mid|end>`). Offline, local weights.
"""

from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path

from . import signatures
from .config import AnalyzerConfig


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
    vectors = signatures.describe(args.reel, scratch, cfg.signatures, cfg.mood, embedder)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    signatures.save_npz(args.out, vectors)
    print(f"embeddings: {len(vectors)} vectors")


if __name__ == "__main__":
    main()
