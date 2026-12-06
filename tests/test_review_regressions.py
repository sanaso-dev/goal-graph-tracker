"""deep-review で見つかった不具合の回帰テスト。"""

import os
import shutil
import stat
import subprocess
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from goalgraph import cli, service, store
from goalgraph.domain import Edge
from tests.conftest import GG, TEST_DATABASE_URL, Result

REPO = Path(__file__).resolve().parent.parent


def test_show_is_consistent_when_goal_is_added_between_reads(
    gg: GG, run: Callable[..., Result], project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    gg("goal", "add", "--kind", "root", "--title", "root")
    original = store.load_edges

    def load_edges_after_concurrent_add(conn: Any, project_id: str) -> list[Edge]:
        monkeypatch.setattr(store, "load_edges", original)
        assert run("goal", "add", "--title", "並行して追加")[0] == 0
        return original(conn, project_id)

    monkeypatch.setattr(store, "load_edges", load_edges_after_concurrent_add)

    code, out = run("show", "GOAL-001")

    assert code == 0, out
    assert out["requires"] == []


def test_cycle_is_prevented_even_if_db_default_isolation_is_repeatable_read(
    gg: GG, project: str
) -> None:
    gg("goal", "add", "--kind", "root", "--title", "root")
    gg("goal", "add", "--title", "A")
    gg("goal", "add", "--title", "B")
    options = conninfo_to_dict(TEST_DATABASE_URL).get("options", "")
    rr_url = make_conninfo(
        TEST_DATABASE_URL,
        options=f"{options} -c default_transaction_isolation=repeatable\\ read",
    )
    holder = psycopg.connect(TEST_DATABASE_URL)
    service.add_edge(
        service.Context(holder, project, "holder"), Edge("GOAL-002", "GOAL-003", "blocked_by"), None
    )
    argv = ["edge", "add", "GOAL-003", "GOAL-002", "--relation", "blocked_by", "--project", project]

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(cli.run, argv, rr_url)
        threading.Event().wait(0.5)
        holder.commit()
        holder.close()
        code, out = future.result(timeout=10)

    assert (code, out["error"]) == (1, "CYCLE")


def test_argument_that_cannot_be_encoded_is_usage_error(run: Callable[..., Result]) -> None:
    run("goal", "add", "--kind", "root", "--title", "root")

    code, out = run("goal", "add", "--title", "bad \udcff")

    assert (code, out["error"]) == (2, "USAGE")


def test_goalgraph_toml_with_invalid_utf8_is_reported(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / ".goalgraph.toml").write_bytes(b'project_id = "\xff"\n')
    monkeypatch.chdir(tmp_path)

    code, out = cli.run(["show"], TEST_DATABASE_URL)

    assert (code, out["error"]) == (1, "PROJECT_NOT_CONFIGURED")


def test_unexpected_exception_is_reported_as_json(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_: Any, **__: Any) -> Any:
        raise RuntimeError("unexpected")

    monkeypatch.setattr(service, "show", boom)

    code, out = cli.run(["show", "--project", "p"], TEST_DATABASE_URL)

    assert (code, out["error"]) == (1, "INTERNAL")


@pytest.fixture
def wrapper_repo(tmp_path: Path) -> Path:
    """bin/gg のコピーと、GG_TOOL_ROOT と引数を表示する偽の .venv/bin/gg を持つリポジトリ。"""
    bin_dir = tmp_path / ".claude/skills/gg-ship/bin"
    bin_dir.mkdir(parents=True)
    shutil.copy(REPO / ".claude/skills/gg-ship/bin/gg", bin_dir / "gg")
    fake = tmp_path / ".venv/bin/gg"
    fake.parent.mkdir(parents=True)
    fake.write_text('#!/bin/sh\nprintf "%s|%s" "$GG_TOOL_ROOT" "$*"\n')
    for path in (bin_dir / "gg", fake):
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return tmp_path


def test_wrapper_passes_its_own_repository_as_tool_root(wrapper_repo: Path) -> None:
    # env ファイルの解釈は Python 側（goalgraph.connection）が持つ。wrapper は読まない
    (wrapper_repo / ".env.local").write_text("export BROKEN\n")
    result = subprocess.run(
        [str(wrapper_repo / ".claude/skills/gg-ship/bin/gg"), "goal", "show"],
        env={**os.environ, "GG_TOOL_ROOT": "/elsewhere"},
        capture_output=True,
        text=True,
        check=False,
    )

    assert (result.returncode, result.stdout) == (0, f"{wrapper_repo.resolve()}|goal show")


def test_undecodable_argument_in_error_details_still_prints_json(
    capsys: pytest.CaptureFixture[str], project: str
) -> None:
    code = cli.main(
        ["edge", "add", "GOAL-001", "\udcff", "--relation", "requires", "--project", project]
    )

    assert code == 2
    assert '"error": "USAGE"' in capsys.readouterr().out
