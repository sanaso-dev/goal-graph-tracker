import os
import sys
import uuid
from collections.abc import Callable, Iterator
from importlib import resources
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from goalgraph import cli
from tests.fake_gh import HOST, FakeGH

# テスト用 DB は compose.yaml の postgres-test。本番の PG* 環境変数は読まない。
DEFAULT_TEST_DATABASE_URL = "postgresql://gg:gg@127.0.0.1:55432/gg_test"
BASE_DATABASE_URL = os.environ.get("GG_TEST_DATABASE_URL", DEFAULT_TEST_DATABASE_URL)
# 別 worktree などで並行する test session と干渉しないよう、session ごとに schema を分ける。
TEST_SCHEMA = f"gg_test_{uuid.uuid4().hex[:12]}"
TEST_DATABASE_URL = make_conninfo(BASE_DATABASE_URL, options=f"-c search_path={TEST_SCHEMA}")

Result = tuple[int, dict[str, Any]]
GG = Callable[..., dict[str, Any]]


def _connect() -> psycopg.Connection[tuple[Any, ...]]:
    try:
        return psycopg.connect(TEST_DATABASE_URL, connect_timeout=3)
    except psycopg.OperationalError as e:
        pytest.fail(f"テスト用 DB に接続できない。`docker compose up -d --wait` を実行する: {e}")


@pytest.fixture(scope="session", autouse=True)
def schema() -> Iterator[None]:
    """session 専用の schema に schema.sql を適用し、終了時に削除する。"""
    sql = resources.files("goalgraph").joinpath("schema.sql").read_text(encoding="utf-8")
    with _connect() as conn:
        conn.execute(f"CREATE SCHEMA {TEST_SCHEMA}")
        conn.execute(sql)
    yield
    with _connect() as conn:
        conn.execute(f"DROP SCHEMA {TEST_SCHEMA} CASCADE")


@pytest.fixture
def db_conn() -> Iterator[psycopg.Connection[tuple[Any, ...]]]:
    with _connect() as conn:
        yield conn


@pytest.fixture
def project() -> str:
    """test ごとに独立した Project。"""
    return f"t-{uuid.uuid4().hex[:12]}"


@pytest.fixture
def run(project: str) -> Callable[..., Result]:
    def _run(*argv: str, actor: str = "tester") -> Result:
        return cli.run([*argv, "--project", project, "--actor", actor], TEST_DATABASE_URL)

    return _run


@pytest.fixture
def gg(run: Callable[..., Result]) -> GG:
    """成功を前提に JSON を返す。"""

    def _gg(*argv: str, **kwargs: Any) -> dict[str, Any]:
        code, out = run(*argv, **kwargs)
        assert code == 0, out
        return out

    return _gg


@pytest.fixture
def fake_gh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeGH:
    """PATH の gh を偽物に差し替え、HOST を gh を呼んでよい host にする。"""
    fake = FakeGH(tmp_path)
    monkeypatch.setenv("PATH", f"{tmp_path}:{Path(sys.executable).parent}")
    monkeypatch.delenv("GH_HOST", raising=False)
    monkeypatch.setenv("GG_GITHUB_HOSTS", f"other.example.com, {HOST.upper()}")
    return fake
