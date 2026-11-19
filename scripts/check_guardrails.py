"""Enforce guardrails.toml: lean layout, approved dependencies, no network/AI leaks, private logs.

Stdlib only, so it adds nothing to the dependency surface. Run: `make guardrails`.
Exit code 1 lists every violation with the rule that failed.
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
INTERNAL_PREFIX = "copycut-"
_SPEC_NAME = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")
_SECRETS = [
    re.compile(r"AKIA[0-9A-Z]{16}"),  # AWS access key id
    re.compile(r"AIza[0-9A-Za-z_\-]{35}"),  # Google API key
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(
        r"(?i)(api[_-]?key|secret|password|token)\s*[:=]\s*['\"][A-Za-z0-9_\-/+=]{20,}['\"]"
    ),
]
_LOG_METHODS = {"debug", "info", "warning", "warn", "error", "exception", "critical", "log"}
_LOGGERS = {"log", "logger", "logging"}


@dataclass(frozen=True, slots=True)
class Violation:
    rule: str
    where: str
    message: str

    def __str__(self) -> str:
        return f"[{self.rule}] {self.where}: {self.message}"


def load_config(root: Path = ROOT) -> dict[str, Any]:
    return tomllib.loads((root / "guardrails.toml").read_text("utf-8"))


def repo_files(root: Path = ROOT) -> list[str]:
    """Tracked + untracked-but-not-ignored files: exactly what could be committed."""
    out = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
        cwd=root, capture_output=True, text=True, check=True,
    )  # fmt: skip
    return sorted(f for f in out.stdout.splitlines() if (root / f).is_file())


def _under(path: str, prefixes: list[str]) -> bool:
    return any(path == p or path.startswith(p.rstrip("/") + "/") for p in prefixes)


# --- layout & size ---------------------------------------------------------------------------


GROUPS = ("server", "studio", "engine", "packages", "apps")  # each lists its approved parts


def check_layout(files: list[str], cfg: dict[str, Any]) -> list[Violation]:
    lay = cfg["layout"]
    out: list[Violation] = []
    for f in files:
        parts = f.split("/")
        if len(parts) == 1:
            if f not in lay["root_files"]:
                out.append(Violation("layout", f, "file not allowed at repo root"))
            continue
        if parts[0] not in lay["root_dirs"]:
            out.append(Violation("layout", f, f"top-level dir '{parts[0]}' not allowed"))
        elif parts[0] in GROUPS and parts[1] not in lay[parts[0]]:
            out.append(Violation("layout", f, f"{parts[0]}/{parts[1]} not approved (needs an ADR)"))
    return out


def check_sizes(root: Path, files: list[str], cfg: dict[str, Any]) -> list[Violation]:
    size = cfg["size"]
    out: list[Violation] = []
    for f in files:
        if f in size["generated"]:
            continue
        p = root / f
        if p.stat().st_size > size["max_file_kb"] * 1024:
            out.append(Violation("size", f, f"larger than {size['max_file_kb']} KB"))
        elif p.suffix in size["source_ext"]:
            n = len(p.read_text("utf-8", errors="replace").splitlines())
            if n > size["max_source_lines"]:
                limit = size["max_source_lines"]
                out.append(Violation("size", f, f"{n} lines > {limit}; split it"))
    return out


# --- dependencies ----------------------------------------------------------------------------


def dep_name(spec: str) -> str | None:
    spec = spec.strip()
    if not spec or spec.startswith(("#", "-")):
        return None
    m = _SPEC_NAME.match(spec)
    return m.group(1).lower().replace("_", "-") if m else None


def declared_deps(root: Path, files: list[str]) -> list[tuple[str, str, str]]:
    """(ecosystem, manifest dir, dependency name) for every declared dependency."""
    out: list[tuple[str, str, str]] = []
    for f in files:
        p, d = root / f, str(Path(f).parent)
        if p.name == "pyproject.toml":
            proj = tomllib.loads(p.read_text("utf-8")).get("project", {})
            specs = list(proj.get("dependencies", []))
            for extra in proj.get("optional-dependencies", {}).values():
                specs.extend(extra)
            out += [("python", d, n) for s in specs if (n := dep_name(s))]
        elif p.name == "requirements-dev.txt":
            lines = p.read_text("utf-8").splitlines()
            out += [("python", d, n) for s in lines if (n := dep_name(s))]
        elif p.name == "package.json" and "node_modules" not in f:
            pkg = json.loads(p.read_text("utf-8"))
            for key in ("dependencies", "devDependencies", "optionalDependencies"):
                out += [("npm", d, n) for n in pkg.get(key, {})]
    return out


def imported_modules(source: str) -> set[str]:
    mods: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            mods.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            mods.add(node.module)
    return mods


def _imports_under(root: Path, files: list[str], prefix: str) -> set[str]:
    mods: set[str] = set()
    for f in files:
        if f.endswith(".py") and _under(f, [prefix]):
            mods |= imported_modules((root / f).read_text("utf-8"))
    return mods


def check_deps(root: Path, files: list[str], cfg: dict[str, Any]) -> list[Violation]:
    out: list[Violation] = []
    allowed = {"python": cfg["deps"]["python"], "npm": cfg["deps"]["npm"]}
    for eco, where, name in declared_deps(root, files):
        loc = f"{where}/{'package.json' if eco == 'npm' else 'manifest'}"
        if eco == "python" and name.startswith(INTERNAL_PREFIX):
            module = name.replace("-", "_")
            used = {m.split(".")[0] for m in _imports_under(root, files, where)}
            if where != "." and module not in used:
                out.append(Violation("deps", loc, f"declares {name} but never imports {module}"))
            continue
        entry = allowed[eco].get(name)
        if entry is None:
            out.append(Violation("deps", loc, f"'{name}' not approved in guardrails.toml"))
        elif where not in entry["where"]:
            out.append(Violation("deps", loc, f"'{name}' approved only in {entry['where']}"))
    return out


# --- imports, renderer purity, privacy, secrets ----------------------------------------------


def _matches(module: str, banned: list[str]) -> str | None:
    return next((b for b in banned if module == b or module.startswith(b + ".")), None)


def check_imports(root: Path, files: list[str], cfg: dict[str, Any]) -> list[Violation]:
    imp = cfg["imports"]
    out: list[Violation] = []
    for f in files:
        if not f.endswith(".py") or f in cfg["size"]["generated"]:
            continue
        for mod in imported_modules((root / f).read_text("utf-8")):
            if (b := _matches(mod, imp["llm_sdks"])) and not _under(f, imp["llm_allowed_in"]):
                out.append(Violation("ai-boundary", f, f"imports {b}: AI SDKs only in assistant"))
            if (b := _matches(mod, imp["network"])) and _under(f, imp["network_banned_in"]):
                out.append(Violation("no-network", f, f"imports {b}: this code runs offline"))
    return out


def _strip_ts_comments(src: str) -> str:
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"(?m)(^|[^:])//.*$", r"\1", src)


def check_renderer(root: Path, files: list[str], cfg: dict[str, Any]) -> list[Violation]:
    r = cfg["renderer"]
    out: list[Violation] = []
    for f in files:
        if _under(f, [r["dir"]]) and f.endswith((".ts", ".tsx")):
            code = _strip_ts_comments((root / f).read_text("utf-8"))
            out += [Violation("renderer-pure", f, f"uses '{b}'") for b in r["banned"] if b in code]
    return out


def _names_in(node: ast.AST) -> set[str]:
    names: set[str] = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Name):
            names.add(n.id.lower())
        elif isinstance(n, ast.Attribute):
            names.add(n.attr.lower())
    return names


def log_leaks(source: str, banned: list[str]) -> list[tuple[int, str]]:
    """(line, name) for log calls whose arguments reference a sensitive-looking name."""
    hits: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(source)):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        target = node.func.value
        if node.func.attr not in _LOG_METHODS or not (
            isinstance(target, ast.Name) and target.id in _LOGGERS
        ):
            continue
        for arg in [*node.args, *(k.value for k in node.keywords)]:
            for name in sorted(_names_in(arg)):
                if any(b in name for b in banned):
                    hits.append((node.lineno, name))
    return hits


def check_privacy(root: Path, files: list[str], cfg: dict[str, Any]) -> list[Violation]:
    out: list[Violation] = []
    for f in files:
        if f.endswith(".py") and "/tests/" not in f:
            src = (root / f).read_text("utf-8")
            for line, name in log_leaks(src, cfg["privacy"]["log_banned_names"]):
                out.append(Violation("privacy-log", f"{f}:{line}", f"log call mentions '{name}'"))
    return out


def check_secrets(root: Path, files: list[str]) -> list[Violation]:
    out: list[Violation] = []
    for f in files:
        if f.endswith("package-lock.json"):
            continue
        text = (root / f).read_text("utf-8", errors="ignore")
        for pat in _SECRETS:
            if m := pat.search(text):
                line = text.count("\n", 0, m.start()) + 1
                out.append(Violation("secret", f"{f}:{line}", "looks like a credential"))
    return out


def run(root: Path = ROOT) -> list[Violation]:
    cfg, files = load_config(root), repo_files(root)
    return [
        *check_layout(files, cfg),
        *check_sizes(root, files, cfg),
        *check_deps(root, files, cfg),
        *check_imports(root, files, cfg),
        *check_renderer(root, files, cfg),
        *check_privacy(root, files, cfg),
        *check_secrets(root, files),
    ]


def main() -> int:
    violations = run()
    for v in violations:
        print(v, file=sys.stderr)
    if violations:
        print(f"\n{len(violations)} guardrail violation(s). See guardrails.toml.", file=sys.stderr)
        return 1
    print("guardrails: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
