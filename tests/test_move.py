"""Project の移動（docs/contract.md の「Project の移動」節）。

移行元は session の test schema、移行先は同じ test DB の別 schema を使う。
"""

import json
import uuid
from collections.abc import Iterator
from importlib import resources
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from goalgraph import cli, move
from goalgraph.errors import GGError
from tests.conftest import BASE_DATABASE_URL, GG, TEST_DATABASE_URL

Conn = psycopg.Connection[tuple[Any, ...]]


@pytest.fixture(scope="module")
def target_url() -> Iterator[str]:
    """移行先。advisory lock は database 単位なので、schema ではなく別の database にする。"""
    name = f"gg_test_dst_{uuid.uuid4().hex[:12]}"
    sql = resources.files("goalgraph").joinpath("schema.sql").read_text(encoding="utf-8")
    url = make_conninfo(BASE_DATABASE_URL, dbname=name)
    with psycopg.connect(BASE_DATABASE_URL, autocommit=True) as conn:
        conn.execute(f"CREATE DATABASE {name}")
    try:
        with psycopg.connect(url) as conn:
            conn.execute(sql)
        yield url
    finally:
        with psycopg.connect(BASE_DATABASE_URL, autocommit=True) as conn:
            conn.execute(f"DROP DATABASE {name} WITH (FORCE)")


def _move(project: str, target_url: str, *, dry_run: bool = False) -> dict[str, int]:
    with psycopg.connect(TEST_DATABASE_URL) as src, psycopg.connect(target_url) as dst:
        return move.move_project(src, dst, project, dry_run=dry_run)


def _rows(url: str, project: str, table: str, order: str) -> list[tuple[Any, ...]]:
    with psycopg.connect(url) as conn:
        return conn.execute(
            f"SELECT * FROM {table} WHERE project_id = %s ORDER BY {order}", (project,)
        ).fetchall()


def _events(url: str, project: str) -> list[dict[str, Any]]:
    with psycopg.connect(url) as conn:
        rows = conn.execute(
            "SELECT id, goal_id, actor, event_type, payload, created_at FROM events "
            "WHERE project_id = %s ORDER BY id",
            (project,),
        ).fetchall()
    keys = ("id", "goal_id", "actor", "event_type", "payload", "created_at")
    return [dict(zip(keys, row, strict=True)) for row in rows]


def _log(gg: GG, *args: str, data: dict[str, Any] | None = None) -> int:
    argv = ["log", "add", *args, "--type", "fact", "--message", "m"]
    if data is not None:
        argv += ["--data", json.dumps(data)]
    event_id: int = gg(*argv)["event"]["id"]
    return event_id


def _other_project_event(project: str, url: str) -> None:
    cli.run(["goal", "add", "--title", "x", "--kind", "root", "--project", f"o-{project}"], url)


def _graph(gg: GG, project: str) -> None:
    gg("goal", "add", "--title", "root", "--kind", "root")
    gg("goal", "add", "--title", "a", "--parent", "GOAL-001")
    gg("goal", "add", "--title", "b", "--parent", "GOAL-001")
    gg("edge", "add", "GOAL-003", "GOAL-002", "--relation", "requires")
    with psycopg.connect(TEST_DATABASE_URL) as conn:
        conn.execute(
            "INSERT INTO goal_issues VALUES (%s, 'GOAL-002', 'github.com/o/r', 7, 'required')",
            (project,),
        )


def test_goals_edges_and_issues_are_copied_as_is(gg: GG, project: str, target_url: str) -> None:
    _graph(gg, project)

    summary = _move(project, target_url)

    for table, order in (
        ("goals", "id"),
        ("goal_edges", "source_id, target_id"),
        ("goal_issues", "goal_id"),
    ):
        assert _rows(target_url, project, table, order) == _rows(
            TEST_DATABASE_URL, project, table, order
        )
    assert (summary["goals"], summary["edges"], summary["issues"]) == (3, 3, 1)


def test_events_keep_order_and_attributes_with_new_ids(
    gg: GG, project: str, target_url: str
) -> None:
    _graph(gg, project)
    # 移行先に別 Project の Event を積んで、id がずれる状況にする
    _other_project_event(project, target_url)

    _move(project, target_url)

    src, dst = _events(TEST_DATABASE_URL, project), _events(target_url, project)
    strip = [{k: v for k, v in e.items() if k != "id"} for e in src]
    assert [{k: v for k, v in e.items() if k != "id"} for e in dst] == strip
    assert [e["id"] for e in dst] == sorted(e["id"] for e in dst)
    assert [e["id"] for e in dst] != [e["id"] for e in src]


def test_event_id_references_are_renumbered(gg: GG, project: str, target_url: str) -> None:
    gg("goal", "add", "--title", "root", "--kind", "root")
    gg("goal", "add", "--title", "a", "--parent", "GOAL-001")
    _other_project_event(project, target_url)
    blocker = _log(gg, "GOAL-002", data={"blocker": {"kind": "external"}})
    first = _log(gg, data={"ship_assignment": {"after_event_id": 0}})
    result = gg("log", "add", "GOAL-002", "--type", "result", "--message", "r")["event"]["id"]
    second = _log(gg, data={"ship_assignment": {"after_event_id": result}})
    _log(gg, data={"ship_assignment_started": {"assignment_event_id": second, "target": "t"}})
    _log(gg, data={"blocker_resolved": blocker})
    closed = {"assignment_event_id": first, "result_event_id": result}
    _log(gg, data={"ship_assignment_closed": closed})

    _move(project, target_url)

    old_to_new = {
        s["id"]: d["id"]
        for s, d in zip(
            _events(TEST_DATABASE_URL, project), _events(target_url, project), strict=True
        )
    }
    data = [e["payload"].get("data") for e in _events(target_url, project)][-6:]
    assert data == [
        {"ship_assignment": {"after_event_id": 0}},
        None,  # result
        {"ship_assignment": {"after_event_id": old_to_new[result]}},
        {"ship_assignment_started": {"assignment_event_id": old_to_new[second], "target": "t"}},
        {"blocker_resolved": old_to_new[blocker]},
        {
            "ship_assignment_closed": {
                "assignment_event_id": old_to_new[first],
                "result_event_id": old_to_new[result],
            }
        },
    ]
    # 付け直した参照で、移行先でも Blocker が解消済みと判定される
    code, out = cli.run(["blockers", "--project", project, "--actor", "t"], target_url)
    assert (code, out["blockers"]) == (0, [])


def test_existing_project_in_target_is_rejected_without_writing(
    gg: GG, project: str, target_url: str
) -> None:
    _graph(gg, project)
    cli.run(["log", "add", "--type", "fact", "--message", "m", "--project", project], target_url)

    with pytest.raises(GGError) as e:
        _move(project, target_url)

    assert e.value.code == "PROJECT_EXISTS"
    assert _rows(target_url, project, "goals", "id") == []


def test_missing_source_project_is_not_found(project: str, target_url: str) -> None:
    with pytest.raises(GGError) as e:
        _move(project, target_url)

    assert e.value.code == "NOT_FOUND"


@pytest.mark.parametrize(
    "data",
    [
        {"blocker_resolved": "1"},
        {"ship_assignment": {"after_event_id": 999999999}},
        {"note": {"other_event_id": 1}},
        {"list": [{"blocker_resolved": 1}]},
    ],
)
def test_unmappable_reference_aborts_without_writing(
    gg: GG, project: str, target_url: str, data: dict[str, Any]
) -> None:
    gg("goal", "add", "--title", "root", "--kind", "root")
    with psycopg.connect(TEST_DATABASE_URL) as conn:  # gg の検査を通らない形も直接入れる
        conn.execute(
            "INSERT INTO events (project_id, actor, event_type, payload) "
            "VALUES (%s, 't', 'fact', %s)",
            (project, psycopg.types.json.Jsonb({"message": "m", "data": data})),
        )

    with pytest.raises(GGError) as e:
        _move(project, target_url)

    assert e.value.code == "EVENT_REFERENCE_INVALID"
    assert _events(target_url, project) == []


def test_reference_to_other_project_event_is_invalid(gg: GG, project: str, target_url: str) -> None:
    gg("goal", "add", "--title", "root", "--kind", "root")
    other = cli.run(
        ["log", "add", "--type", "fact", "--message", "m", "--project", f"o-{project}"],
        TEST_DATABASE_URL,
    )[1]["event"]["id"]
    _log(gg, data={"ship_assignment": {"after_event_id": other}})

    with pytest.raises(GGError) as e:
        _move(project, target_url)

    assert e.value.code == "EVENT_REFERENCE_INVALID"


def test_same_database_times_out_instead_of_hanging(gg: GG, project: str) -> None:
    gg("goal", "add", "--title", "root", "--kind", "root")

    with pytest.raises(GGError) as e:
        _move(project, TEST_DATABASE_URL)

    assert e.value.code == "LOCK_TIMEOUT"


def test_dry_run_writes_nothing(gg: GG, project: str, target_url: str) -> None:
    _graph(gg, project)

    summary = _move(project, target_url, dry_run=True)

    assert summary["goals"] == 3
    assert _rows(target_url, project, "goals", "id") == []
    assert _events(target_url, project) == []


def test_source_is_left_untouched(gg: GG, project: str, target_url: str) -> None:
    _graph(gg, project)
    before = _events(TEST_DATABASE_URL, project)

    _move(project, target_url)

    assert _events(TEST_DATABASE_URL, project) == before


# --- main（env ファイルから接続先を選ぶ） ---


def _env_lines(url: str) -> str:
    names = {
        "host": "GG_DB_HOST",
        "port": "GG_DB_PORT",
        "user": "GG_DB_USER",
        "password": "GG_DB_PASSWORD",
        "dbname": "GG_DB_NAME",
        "options": "GG_DB_OPTIONS",
    }
    params = conninfo_to_dict(url)
    return "".join(f"{names[k]}={v}\n" for k, v in params.items() if k in names and v)


def test_main_moves_between_env_files(
    gg: GG,
    project: str,
    target_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _graph(gg, project)
    (tmp_path / ".env.local").write_text(_env_lines(TEST_DATABASE_URL))
    (tmp_path / ".env.lake.local").write_text(_env_lines(target_url))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PGHOST", "other.invalid")

    code = move.main(["--project", project, "--to", "lake"])

    out = json.loads(capsys.readouterr().out)
    assert code == 0, out
    assert out == {
        "project_id": project,
        "from": "default",
        "to": "lake",
        "dry_run": False,
        "goals": 3,
        "edges": 3,
        "issues": 1,
        "events": len(_events(TEST_DATABASE_URL, project)),
    }
    assert len(_rows(target_url, project, "goals", "id")) == 3


@pytest.mark.parametrize(
    ("files", "argv", "error"),
    [
        ({".env.local": "PGHOST=h\n"}, ["--to", "lake"], "DATABASE_NOT_CONFIGURED"),
        ({".env.local": "GG_DB_HOST=h\n"}, ["--to", "lake"], "DATABASE_NOT_CONFIGURED"),
        ({}, ["--to", "default", "--from", "default"], "USAGE"),
        ({}, ["--to", "../x"], "USAGE"),
    ],
)
def test_main_rejects_bad_configuration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    files: dict[str, str],
    argv: list[str],
    error: str,
) -> None:
    for name, text in files.items():
        (tmp_path / name).write_text(text)
    monkeypatch.chdir(tmp_path)

    code = move.main(["--project", "p", *argv])

    assert code != 0
    assert json.loads(capsys.readouterr().out)["error"] == error


def test_main_does_not_leak_password(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    secret = "s3cret-pw-not-in-output"
    lines = f"GG_DB_HOST=127.0.0.1\nGG_DB_PORT=55432\nGG_DB_USER=gg\nGG_DB_PASSWORD={secret}\n"
    (tmp_path / ".env.local").write_text(lines)
    (tmp_path / ".env.lake.local").write_text(lines)
    monkeypatch.chdir(tmp_path)

    code = move.main(["--project", "p", "--to", "lake"])

    output = capsys.readouterr().out
    assert code == 1
    assert json.loads(output)["error"] == "DB_UNAVAILABLE"
    assert secret not in output
