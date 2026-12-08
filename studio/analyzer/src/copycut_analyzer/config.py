"""Analyzer configuration, loaded from analyzer_config.toml (never hard-coded at call sites)."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True)
class AnalyzerConfig:
    layout: dict[str, Any]
    cuts: dict[str, Any]
    regions: dict[str, Any]
    text: dict[str, Any]
    audio: dict[str, Any]
    mood: dict[str, Any]
    transitions: dict[str, Any]
    signatures: dict[str, Any]
    models: dict[str, Any]
    overlay_text: dict[str, Any]
    effects: dict[str, Any]
    florence_text: dict[str, Any]
    grid: dict[str, Any]
    insets: dict[str, Any]
    smears: dict[str, Any]
    ingest: dict[str, Any]

    @classmethod
    def load(cls, path: Path | None = None) -> AnalyzerConfig:
        if path is None:
            ref = resources.files("copycut_analyzer").joinpath("analyzer_config.toml")
            text = ref.read_text("utf-8")
        else:
            text = path.read_text("utf-8")
        c = tomllib.loads(text)
        return cls(
            c["layout"], c["cuts"], c["regions"], c["text"], c["audio"], c["mood"],
            c["transitions"], signatures=c["signatures"], models=c["models"],
            overlay_text=c["overlay_text"], effects=c["effects"],
            florence_text=c["florence_text"], grid=c["grid"], insets=c["insets"],
            smears=c["smears"],
            ingest=c["ingest"],
        )  # fmt: skip
