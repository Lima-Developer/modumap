"""Discover Python files and map them to module names.

Only ``*.py`` files are ever read. Secrets files such as ``.env*`` are never opened.
"""

from __future__ import annotations

import fnmatch
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from modumap.config import Config


@dataclass(frozen=True)
class SourceFile:
    path: Path  # absolute
    rel: str  # posix path relative to repo root
    module: str  # canonical dotted module name
    aliases: tuple[str, ...]  # every dotted name this file can be imported as
    is_test: bool
    is_package: bool  # True for __init__.py


def _git_files(root: Path) -> list[Path] | None:
    git = shutil.which("git")
    if not git or not (root / ".git").exists():
        return None
    try:
        proc = subprocess.run(
            [git, "ls-files", "--cached", "--others", "--exclude-standard", "-z", "--", "*.py"],
            cwd=root,
            capture_output=True,
            timeout=30,
            check=True,
        )
    except (subprocess.SubprocessError, OSError):
        return None
    return [root / p for p in proc.stdout.decode("utf-8", "replace").split("\0") if p]


def _walk_files(root: Path, exclude_dirs: frozenset[str]) -> list[Path]:
    found: list[Path] = []
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            entries = sorted(current.iterdir())
        except OSError:
            continue
        for entry in entries:
            if entry.is_symlink():
                continue
            if entry.is_dir():
                if entry.name not in exclude_dirs and not entry.name.endswith(".egg-info"):
                    stack.append(entry)
            elif entry.suffix == ".py":
                found.append(entry)
    return found


def _module_names(path: Path, roots: list[Path]) -> list[str]:
    names: list[str] = []
    for root in roots:
        try:
            rel = path.relative_to(root)
        except ValueError:
            continue
        parts = list(rel.with_suffix("").parts)
        if parts and parts[-1] == "__init__":
            parts = parts[:-1]
        if parts and all(p.isidentifier() for p in parts):
            names.append(".".join(parts))
    return names


def _matches(rel: str, patterns: list[str]) -> bool:
    name = rel.rsplit("/", 1)[-1]
    for pattern in patterns:
        if fnmatch.fnmatch(name, pattern) or fnmatch.fnmatch(rel, pattern):
            return True
        if pattern.startswith("**/") and fnmatch.fnmatch("/" + rel, "*/" + pattern[3:]):
            return True
    return False


def scan(cfg: Config) -> list[SourceFile]:
    root = cfg.root
    paths = _git_files(root) if cfg.use_git else None
    if paths is None:
        paths = _walk_files(root, cfg.exclude_dirs)
    roots = sorted(cfg.source_roots, key=lambda r: len(r.parts), reverse=True)

    files: list[SourceFile] = []
    seen_modules: set[str] = set()
    for path in sorted(set(paths)):
        if not path.is_file() or path.suffix != ".py":
            continue
        rel = path.relative_to(root).as_posix()
        if any(part in cfg.exclude_dirs for part in Path(rel).parts[:-1]):
            continue
        if cfg.exclude_globs and _matches(rel, cfg.exclude_globs):
            continue
        names = [n for n in _module_names(path, roots) if n]
        if not names:
            continue
        module = names[0]
        if module in seen_modules:
            continue
        seen_modules.add(module)
        files.append(
            SourceFile(
                path=path,
                rel=rel,
                module=module,
                aliases=tuple(dict.fromkeys(names)),
                is_test=_matches(rel, cfg.test_globs),
                is_package=path.name == "__init__.py",
            )
        )
    return files
