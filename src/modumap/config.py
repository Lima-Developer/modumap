"""Configuration loading from ``modumap.toml`` or ``[tool.modumap]`` in ``pyproject.toml``."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_EXCLUDE_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "env",
        ".env",
        "node_modules",
        "__pycache__",
        ".hypothesis",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".tox",
        ".nox",
        ".modumap",
        "build",
        "dist",
        "site-packages",
        ".idea",
        ".vscode",
        ".eggs",
    }
)

DEFAULT_EDGE_WEIGHTS: dict[str, float] = {
    "calls": 1.0,
    "inherits": 0.8,
    "uses_type": 0.6,
    "references": 0.5,
    "reads_global": 0.4,
    "decorated_by": 0.05,
}


@dataclass
class Config:
    root: Path
    out_dir: Path
    source_roots: list[Path] = field(default_factory=list)
    exclude_dirs: frozenset[str] = DEFAULT_EXCLUDE_DIRS
    exclude_globs: list[str] = field(default_factory=list)
    test_globs: list[str] = field(
        default_factory=lambda: ["test_*.py", "*_test.py", "conftest.py", "**/tests/**", "**/__tests__/**"]
    )
    resolution: float = 1.0
    seed: int = 42
    lexical_weight: float = 0.8
    adjacency_weight: float = 0.3
    edge_weights: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_EDGE_WEIGHTS))
    min_context_size: int = 3
    renames: dict[str, str] = field(default_factory=dict)
    pins: dict[str, list[str]] = field(default_factory=dict)
    plan_strategy: str = "auto"  # auto | layered | by-context
    god_file_loc: int = 500
    use_git: bool = True


def _read_toml(path: Path) -> dict:
    try:
        with path.open("rb") as fh:
            return tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def load_config(root: Path, out_dir: Path | None = None) -> Config:
    """Build a Config for ``root``, merging user settings over the defaults."""
    root = root.resolve()
    settings: dict = {}
    own = root / "modumap.toml"
    pyproject = _read_toml(root / "pyproject.toml")
    if own.is_file():
        settings = _read_toml(own)
    else:
        settings = pyproject.get("tool", {}).get("modumap", {})

    cfg = Config(root=root, out_dir=(out_dir or root / ".modumap").resolve())

    roots: list[Path] = []
    for entry in settings.get("source_roots", []):
        roots.append((root / entry).resolve())
    pytest_paths = pyproject.get("tool", {}).get("pytest", {}).get("ini_options", {}).get("pythonpath", [])
    if isinstance(pytest_paths, str):
        pytest_paths = pytest_paths.split()
    for entry in pytest_paths:
        roots.append((root / entry).resolve())
    if (root / "src").is_dir():
        roots.append((root / "src").resolve())
    roots.append(root)
    seen: set[Path] = set()
    cfg.source_roots = [r for r in roots if r.is_dir() and not (r in seen or seen.add(r))]

    cfg.exclude_dirs = DEFAULT_EXCLUDE_DIRS | frozenset(settings.get("exclude_dirs", []))
    cfg.exclude_globs = list(settings.get("exclude", []))
    if "tests" in settings:
        cfg.test_globs = list(settings["tests"])
    cluster = settings.get("clustering", {})
    cfg.resolution = float(cluster.get("resolution", cfg.resolution))
    cfg.seed = int(cluster.get("seed", cfg.seed))
    cfg.lexical_weight = float(cluster.get("lexical_weight", cfg.lexical_weight))
    cfg.adjacency_weight = float(cluster.get("adjacency_weight", cfg.adjacency_weight))
    cfg.min_context_size = int(cluster.get("min_context_size", cfg.min_context_size))
    cfg.edge_weights.update({k: float(v) for k, v in cluster.get("weights", {}).items()})
    contexts = settings.get("contexts", {})
    cfg.renames = {str(k): str(v) for k, v in contexts.get("rename", {}).items()}
    cfg.pins = {str(k): [str(p) for p in v] for k, v in contexts.get("pin", {}).items()}
    plan = settings.get("plan", {})
    cfg.plan_strategy = str(plan.get("strategy", cfg.plan_strategy))
    cfg.god_file_loc = int(plan.get("god_file_loc", cfg.god_file_loc))
    cfg.use_git = bool(settings.get("git", True))
    return cfg
