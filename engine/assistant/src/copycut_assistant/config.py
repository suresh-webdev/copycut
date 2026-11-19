from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CONFIG = Path(__file__).resolve().parents[2] / "config.toml"


@dataclass(frozen=True, slots=True)
class AssistantConfig:
    provider: str
    model: str
    timeout_s: float
    max_retries: int
    max_frames_per_request: int

    @classmethod
    def load(cls, path: Path = DEFAULT_CONFIG) -> AssistantConfig:
        c = tomllib.loads(path.read_text("utf-8"))["llm"]
        cfg = cls(
            provider=c["provider"],
            model=c["model"],
            timeout_s=float(c["timeout_s"]),
            max_retries=int(c["max_retries"]),
            max_frames_per_request=int(c["max_frames_per_request"]),
        )
        if cfg.max_frames_per_request > 8:
            raise ValueError("privacy: max_frames_per_request must be <= 8")
        return cfg
