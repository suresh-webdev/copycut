"""Download the analyzer's self-hosted models once (`make models`). Setup only: analysis itself
never touches the network. Each file is fetched at the pinned revision and its sha256 checked
against [models.<name>.sha256] in analyzer_config.toml; `--pin` records the hashes instead.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
import tomllib
from pathlib import Path

from huggingface_hub import hf_hub_download

CONFIG = Path(__file__).resolve().parents[1] / (
    "services/analyzer/src/copycut_analyzer/analyzer_config.toml"
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pin", action="store_true", help="print sha256 lines to pin in config")
    args = parser.parse_args()
    models = tomllib.loads(CONFIG.read_text("utf-8"))["models"]
    root = Path(os.environ.get("COPYCUT_MODELS_DIR") or models["dir"]).expanduser()
    bad = 0
    for name, spec in ((k, v) for k, v in models.items() if isinstance(v, dict)):
        target = root / name
        pinned: dict[str, str] = spec.get("sha256", {})
        for file in spec["files"]:
            path = Path(
                hf_hub_download(spec["repo"], file, revision=spec["revision"], local_dir=target)
            )
            got = sha256(path)
            if args.pin:
                print(f'[models.{name}.sha256] "{file}" = "{got}"')
            elif pinned.get(file) != got:
                print(f"models: {name} file hash mismatch or not pinned", file=sys.stderr)
                bad += 1
        print(f"models: {name} ok files={len(spec['files'])}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
