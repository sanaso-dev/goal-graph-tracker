"""接続先の解決。規則の正本は docs/contract.md の「接続先」節。

tool root（goal-graph リポジトリ。bin/gg が GG_TOOL_ROOT で渡す）の env ファイルと、
`.goalgraph.toml` の `database` から接続文字列を決める。ファイルの読み込みだけを行い、
環境変数への反映は `apply` に分ける。
"""

import re
from collections.abc import Mapping, MutableMapping
from dataclasses import dataclass
from pathlib import Path

from psycopg.conninfo import make_conninfo

from goalgraph.errors import GGError

DEFAULT_ENV_FILE = ".env.local"
_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# GG_DB_* → libpq の接続パラメータ
GG_DB_PARAMS = {
    "GG_DB_HOST": "host",
    "GG_DB_PORT": "port",
    "GG_DB_NAME": "dbname",
    "GG_DB_USER": "user",
    "GG_DB_PASSWORD": "password",
    "GG_DB_SSLMODE": "sslmode",
    "GG_DB_SSLROOTCERT": "sslrootcert",
    "GG_DB_CONNECT_TIMEOUT": "connect_timeout",
    "GG_DB_OPTIONS": "options",
}
LEGACY_WARNING = (
    "gg: warning: .env.local の PG* による接続は移行期間の fallback。"
    "GG_DB_* に書き換える（docs/deployment.md の「クライアント側」）"
)


@dataclass(frozen=True)
class Resolved:
    # 空なら libpq の PG* 環境変数で接続する（移行期間の fallback）
    conninfo: str
    # 環境変数に設定する値（既に設定されているものは含まない）
    env_set: dict[str, str]
    # 接続前にプロセスの PG* 環境変数を取り除くか
    strip_pg: bool
    warning: str | None


def env_file_name(database: str | None) -> str:
    return DEFAULT_ENV_FILE if database is None else f".env.{database}.local"


def resolve(database: str | None, tool_root: Path | None, environ: Mapping[str, str]) -> Resolved:
    default = _read(tool_root / DEFAULT_ENV_FILE) if tool_root is not None else {}
    others = {k: v for k, v in default.items() if not _is_db_key(k)}

    if database is not None:
        name = env_file_name(database)
        if tool_root is None:
            raise GGError(
                "DATABASE_NOT_CONFIGURED",
                f"database = {database!r} だが GG_TOOL_ROOT が無い（bin/gg から起動する）",
            )
        named = _read(tool_root / name)
        for key in named:
            if key not in GG_DB_PARAMS:
                raise GGError("ENV_FILE_INVALID", f"{name}: GG_DB_* 以外の KEY は書かない: {key}")
        conninfo = _conninfo(named)
        if conninfo is None:
            raise GGError(
                "DATABASE_NOT_CONFIGURED",
                f"database = {database!r} の接続先が無い: tool root の {name} に GG_DB_* を書く",
            )
        return Resolved(conninfo, _missing(others, environ), True, None)

    conninfo = _conninfo(default)
    if conninfo is not None:
        if any(k.startswith("PG") for k in default):
            raise GGError(
                "ENV_FILE_INVALID",
                f"{DEFAULT_ENV_FILE}: GG_DB_* と PG* を混ぜない（PG* を GG_DB_* に書き換える）",
            )
        return Resolved(conninfo, _missing(others, environ), True, None)

    # 移行期間の fallback: 従来どおり .env.local の値を（PG* を含めて）環境変数に足す
    return Resolved("", _missing(default, environ), False, LEGACY_WARNING)


def apply(resolved: Resolved, environ: MutableMapping[str, str]) -> None:
    if resolved.strip_pg:
        for key in [k for k in environ if k.startswith("PG")]:
            del environ[key]
    environ.update(resolved.env_set)


def _is_db_key(key: str) -> bool:
    return key.startswith(("PG", "GG_DB_"))


def _missing(values: Mapping[str, str], environ: Mapping[str, str]) -> dict[str, str]:
    return {k: v for k, v in values.items() if k not in environ}


def _conninfo(values: Mapping[str, str]) -> str | None:
    params = {GG_DB_PARAMS[k]: v for k, v in values.items() if k in GG_DB_PARAMS and v}
    return make_conninfo(**params) if params else None


def _read(path: Path) -> dict[str, str]:
    """env ファイルを読む。無ければ空。message には値を含めない。"""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError) as e:
        raise GGError("ENV_FILE_INVALID", f"{path.name} を読めない: {type(e).__name__}") from e
    values: dict[str, str] = {}
    for n, raw in enumerate(text.split("\n"), start=1):
        line = raw.removesuffix("\r")
        if line == "" or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        if not sep:
            raise GGError("ENV_FILE_INVALID", f"{path.name} line {n}: KEY=VALUE の形式でない")
        if not _KEY.fullmatch(key):
            raise GGError(
                "ENV_FILE_INVALID", f"{path.name} line {n}: KEY が不正（export や空白は書かない）"
            )
        if key.startswith("GG_DB_") and key not in GG_DB_PARAMS:
            raise GGError("ENV_FILE_INVALID", f"{path.name} line {n}: 未知の GG_DB_* の KEY")
        values[key] = value
    return values
