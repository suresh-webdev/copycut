"""Match a template from what the phone sends (ADR 0005): profiles, never videos.

    python -m copycut_footage.match_job --template FILE --bundle ZIP --out project.json

The bundle is a zip of `manifest.json` (`{"clips": [{"key", "durationMs", "width", "height",
"fps", "hdr"}]}`, at most `MAX_CLIPS`) and one `<key>/` profile folder per clip (profile.py
format). Untrusted input: names are checked before anything is written (no zip slip), sizes
are capped, profiles load through `profile.load` (JSON + raw float32, no pickle). The caller
deletes the bundle and the work folder when the job ends. Prints ids and counts only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from copycut_media import MediaLimits, probe
from copycut_schema import validate_project
from copycut_schema.migrate import migrate

from .config import MatchConfig
from .content import Vectors, read_npz
from .fill import FootageAsset, template_fit
from .match import match_profiles
from .profile import Profile, load
from .soundtrack import read_soundtrack

MAX_CLIPS = 200
MAX_UNPACKED = 512 * 1024 * 1024  # bytes: a profile is KB-MB; anything near this is not one
_NAME = re.compile(r"^(manifest\.json|[0-9a-f]{64}/[A-Za-z0-9_.]+)$")
_KEY = re.compile(r"^[0-9a-f]{64}$")


def unpack(bundle: Path, into: Path) -> dict[str, Any]:
    """Checked extraction; returns the manifest."""
    with zipfile.ZipFile(bundle) as z:
        infos = z.infolist()
        if any(not _NAME.match(i.filename) for i in infos):
            raise ValueError("unexpected file in bundle")
        if sum(i.file_size for i in infos) > MAX_UNPACKED:
            raise ValueError("bundle too large")
        for i in infos:
            target = into / i.filename
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(z.read(i))
    manifest: dict[str, Any] = json.loads((into / "manifest.json").read_text("utf-8"))
    return manifest


def clips_from(manifest: dict[str, Any], profiles: Path) -> list[tuple[FootageAsset, Profile]]:
    """Each manifest clip with its profile; assets get neutral ids (clip_01…) and their key as
    the uri, so the phone knows which of its videos each slot uses."""
    entries = manifest.get("clips", [])
    if not isinstance(entries, list) or not 0 < len(entries) <= MAX_CLIPS:
        raise ValueError("manifest needs 1-200 clips")
    out: list[tuple[FootageAsset, Profile]] = []
    for n, c in enumerate(entries, start=1):
        key = str(c["key"])
        if not _KEY.match(key):
            raise ValueError("bad clip key")
        prof = load(profiles, key, None, allow_previous=True)
        if prof is None:
            raise ValueError("a clip's profile is missing or unreadable")
        w, h, dur = int(c["width"]), int(c["height"]), int(c["durationMs"])
        if w <= 0 or h <= 0 or dur <= 0:
            raise ValueError("bad clip facts")
        hdr = str(c.get("hdr", "none"))
        order = c.get("captureOrder")
        if order is not None and (type(order) is not int or not 0 <= order < len(entries)):
            raise ValueError("bad capture order")
        asset = FootageAsset(
            f"clip_{n:02d}", dur, w, h, float(c.get("fps") or 30.0), key, hdr, order
        )
        out.append((asset, prof))
    return out


def look_checkable(clips: list[tuple[FootageAsset, Profile]], refs: Vectors | None) -> bool:
    """Whether "does this clip look like the reference shot" can be asked of every clip: the
    template has reference vectors and each clip carries vectors of their size. When it cannot,
    a gallery of unrelated footage still scores a full fit (measured: 7 clips scored 100% on
    every template without vectors, 27-100% with them)."""
    if not refs:
        return False
    size = next(iter(refs.values())).numel()
    return all(p.embeddings and p.embeddings[0][1].numel() == size for _, p in clips)


def main() -> None:
    ap = argparse.ArgumentParser(description="Fill a template from a bundle of clip profiles.")
    ap.add_argument("--template", type=Path, required=True)
    ap.add_argument("--bundle", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument(
        "--embeddings", type=Path, help="reference vectors; defaults to a template sidecar"
    )
    ap.add_argument("--music", type=Path, help="approved soundtrack, defaults to a .m4a sidecar")
    ap.add_argument("--template-revision", help="expected revision for catalog soundtrack binding")
    args = ap.parse_args()
    template_data = args.template.read_bytes()
    if (
        args.template_revision
        and hashlib.sha256(template_data).hexdigest() != args.template_revision
    ):
        raise SystemExit("template changed after soundtrack selection")
    template = migrate(json.loads(template_data))
    with tempfile.TemporaryDirectory(prefix="copycut-match-") as tmp:
        work = Path(tmp)
        try:
            clips = clips_from(unpack(args.bundle, work), work)
        except (ValueError, KeyError, TypeError, zipfile.BadZipFile) as e:
            raise SystemExit(f"rejected: {e}") from None
        sidecar = args.embeddings or args.template.with_suffix(".npz")
        if args.embeddings is None and not sidecar.is_file():
            sidecar = args.template.parent.parent / "build/embeddings" / sidecar.name
        refs = read_npz(sidecar) if sidecar.is_file() else None
        cfg = MatchConfig.load()
        audio = args.music or args.template.with_suffix(".m4a")
        soundtrack = None
        if args.music is not None or audio.is_file():
            info = probe(audio, MediaLimits.load())
            if info.audio_codec is None:
                raise SystemExit("template soundtrack has no audio track")
            offset = (template.get("music") or {}).get("offsetMs", 0)
            soundtrack = read_soundtrack(audio, offset, template["meta"]["durationMs"], cfg)
        project, summary, _ = match_profiles(template, clips, cfg, refs, soundtrack)
        looked = look_checkable(clips, refs)
    validate_project(project)
    args.out.write_text(json.dumps(project), encoding="utf-8")
    # the server reads this next to the result: an unfit match never becomes a project
    fit = {**template_fit(project, cfg), "lookChecked": looked}
    args.out.with_name("fit.json").write_text(json.dumps(fit), encoding="utf-8")
    print(f"slots: {summary.good} good, {summary.usable} usable, {summary.missing} empty")
    print(f"fit: {fit['percent']}%, look check {'on' if looked else 'OFF: vectors missing'}")


if __name__ == "__main__":
    main()
