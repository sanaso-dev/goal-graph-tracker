"""project_id・接続先の名前・actor の解決。解決順は docs/contract.md の「Project」節。"""

import getpass
import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from goalgraph import gitinfo
from goalgraph.domain import validate_project_id
from goalgraph.errors import GGError

CONFIG_FILE = ".goalgraph.toml"
_OWNER = re.compile(r"[^/\s]+/[^/\s]+")
# env ファイル名（.env.<database>.local）に入るので `.` と `/` を許さない
_DATABASE = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")


@dataclass(frozen=True)
class ProjectConfig:
    project_id: str
    # Issue を扱ってよい `<host>/<owner>`（小文字）。None なら owner では絞らない
    github_owners: frozenset[str] | None = None
    # 接続先の名前（docs/contract.md の「接続先」節）。None なら tool root の .env.local
    database: str | None = None


def resolve_project(explicit: str | None, cwd: Path | None = None) -> ProjectConfig:
    if explicit:
        return ProjectConfig(validate_project_id(explicit))
    # Git root の外（親ディレクトリなど）の別 Project へフォールバックしない
    root = gitinfo.toplevel(cwd)
    if root is None:
        raise GGError(
            "PROJECT_NOT_CONFIGURED",
            f"Git root を取得できない（Git リポジトリの外、または git rev-parse が失敗した）。"
            f"{CONFIG_FILE} は Git root でだけ探す",
        )
    path = root / CONFIG_FILE
    if not path.is_file():
        raise GGError("PROJECT_NOT_CONFIGURED", f"Git root に {CONFIG_FILE} が無い: {root}")
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
        raise GGError("PROJECT_NOT_CONFIGURED", f"{path} を読めない: {e}") from e
    project_id = data.get("project_id")
    if not isinstance(project_id, str):
        raise GGError("PROJECT_NOT_CONFIGURED", f"{path} に project_id が無い")
    return ProjectConfig(
        validate_project_id(project_id), _github_owners(path, data), _database(path, data)
    )


def _database(path: Path, data: dict[str, object]) -> str | None:
    raw = data.get("database")
    if raw is None:
        return None
    if not isinstance(raw, str) or not _DATABASE.fullmatch(raw):
        raise GGError(
            "PROJECT_NOT_CONFIGURED", f"{path} の database は {_DATABASE.pattern} の文字列にする"
        )
    return raw


def _github_owners(path: Path, data: dict[str, object]) -> frozenset[str] | None:
    raw = data.get("github_owners")
    if raw is None:
        return None
    if not isinstance(raw, list) or not all(
        isinstance(o, str) and _OWNER.fullmatch(o.strip()) for o in raw
    ):
        raise GGError(
            "PROJECT_NOT_CONFIGURED", f'{path} の github_owners は "<host>/<owner>" の配列にする'
        )
    return frozenset(o.strip().lower() for o in raw)


def resolve_project_id(explicit: str | None, cwd: Path | None = None) -> str:
    return resolve_project(explicit, cwd).project_id


def resolve_actor(explicit: str | None) -> str:
    if explicit or (explicit := os.environ.get("GG_ACTOR")):
        return explicit
    try:
        return getpass.getuser()
    except (OSError, KeyError):  # USER 等が無く passwd にも無い container
        return "unknown"
