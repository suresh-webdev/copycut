from pathlib import Path

import pytest

from aurashot_assistant.config import AssistantConfig


def test_default_config_loads() -> None:
    cfg = AssistantConfig.load()
    assert cfg.provider and cfg.model
    assert cfg.max_frames_per_request <= 8


def test_frame_cap_enforced(tmp_path: Path) -> None:
    p = tmp_path / "c.toml"
    p.write_text(
        '[llm]\nprovider="x"\nmodel="y"\ntimeout_s=1\nmax_retries=0\nmax_frames_per_request=50\n'
    )
    with pytest.raises(ValueError):
        AssistantConfig.load(p)
