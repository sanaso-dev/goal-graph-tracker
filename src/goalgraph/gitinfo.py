"""カレントディレクトリの Git から、検証対象の Revision と作業対象の root を取得する。

取得できなければ None。
"""

import subprocess
from pathlib import Path


def _git(*args: str, cwd: Path | None = None) -> str | None:
    try:
        result = subprocess.run(
            ["git", *args], capture_output=True, text=True, timeout=5, check=False, cwd=cwd
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip()


def head_commit() -> str | None:
    return _git("rev-parse", "HEAD") or None


def origin_url() -> str | None:
    return _git("remote", "get-url", "origin") or None


def is_dirty() -> bool | None:
    status = _git("status", "--porcelain")
    return None if status is None else status != ""


def toplevel(cwd: Path | None = None) -> Path | None:
    """作業ツリーの root（worktree ではその worktree の root）。"""
    root = _git("rev-parse", "--show-toplevel", cwd=cwd)
    return Path(root) if root else None
