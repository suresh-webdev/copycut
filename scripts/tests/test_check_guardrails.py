from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "check_guardrails", Path(__file__).resolve().parents[1] / "check_guardrails.py"
)
assert _SPEC and _SPEC.loader
g: ModuleType = importlib.util.module_from_spec(_SPEC)
sys.modules["check_guardrails"] = g
_SPEC.loader.exec_module(g)

CFG = g.load_config()


def test_repository_passes() -> None:
    assert [str(v) for v in g.run()] == []


@pytest.mark.parametrize(
    ("spec", "name"),
    [("uvicorn[standard]>=0.30", "uvicorn"), ("Pydantic_Settings", "pydantic-settings"),
     ("-e packages/media", None), ("# comment", None), ("", None)],
)  # fmt: skip
def test_dep_name(spec: str, name: str | None) -> None:
    assert g.dep_name(spec) == name


def test_layout_rejects_stray_files_and_unapproved_services() -> None:
    files = ["NOTES.md", "services/newsvc/x.py", "random/x.py", "README.md", "services/api/a.py"]
    rules = {v.where for v in g.check_layout(files, CFG)}
    assert rules == {"NOTES.md", "services/newsvc/x.py", "random/x.py"}


def test_unapproved_and_misplaced_deps(tmp_path: Path) -> None:
    (tmp_path / "services/footage").mkdir(parents=True)
    (tmp_path / "services/footage/pyproject.toml").write_text(
        '[project]\nname="x"\ndependencies=["leftpad", "fastapi"]\n'
    )
    msgs = [v.message for v in g.check_deps(tmp_path, ["services/footage/pyproject.toml"], CFG)]
    assert any("'leftpad' not approved" in m for m in msgs)
    assert any("'fastapi' approved only in" in m for m in msgs)


def test_ai_sdk_and_network_boundaries(tmp_path: Path) -> None:
    files = {
        "services/footage/src/a.py": "import requests\nfrom openai import OpenAI\n",
        "services/assistant/src/b.py": "import google.genai\n",
        "services/api/src/c.py": "import httpx\n",
    }
    for f, src in files.items():
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text(src)
    rules = sorted((v.rule, v.where) for v in g.check_imports(tmp_path, list(files), CFG))
    assert rules == [("ai-boundary", "services/footage/src/a.py"),
                     ("no-network", "services/footage/src/a.py")]  # fmt: skip


def test_renderer_purity_ignores_comments(tmp_path: Path) -> None:
    f = "services/renderer/src/x.ts"
    (tmp_path / f).parent.mkdir(parents=True)
    code = "// no Math.random() here\nconst u = 'https://x';\nconst t = Date.now();\n"
    (tmp_path / f).write_text(code)
    assert [v.message for v in g.check_renderer(tmp_path, [f], CFG)] == ["uses 'Date.now('"]


def test_log_leaks() -> None:
    banned = CFG["privacy"]["log_banned_names"]
    src = (
        "log.info('ok id=%s', project_id)\n"
        "log.info('bad %s', src_path)\n"
        "logger.warning(f'title {layer.text}')\n"
        "print(file_name)\n"
    )
    assert g.log_leaks(src, banned) == [(2, "src_path"), (3, "text")]


def test_secret_detection(tmp_path: Path) -> None:
    fake = "abcdefghij" * 3  # built at runtime so this file doesn't trip the scanner itself
    (tmp_path / "a.py").write_text(f'API_KEY = "{fake}"\n')
    (tmp_path / "b.py").write_text("key = os.environ['API_KEY']\n")
    assert [v.where for v in g.check_secrets(tmp_path, ["a.py", "b.py"])] == ["a.py:1"]
