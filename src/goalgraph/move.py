"""1 つの Project を別の DB へ移す管理者用 script。

規則の正本は docs/contract.md の「Project の移動」節。

`gg` の command ではない（Skill から使わない）。goal-graph リポジトリ直下で
`.venv/bin/python -m goalgraph.move --project ID --to NAME` として実行する。
"""

import argparse
import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from goalgraph import connection
from goalgraph.domain import validate_project_id
from goalgraph.errors import GGError

Conn = psycopg.Connection[tuple[Any, ...]]

DEFAULT = "default"
LOCK_TIMEOUT = "10s"
_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
# docs/contract.md の「Event の id を持つ field」。payload からの path
EVENT_ID_FIELDS: tuple[tuple[str, ...], ...] = (
    ("data", "blocker_resolved"),
    ("data", "ship_assignment", "after_event_id"),
    ("data", "ship_assignment_started", "assignment_event_id"),
    ("data", "ship_assignment_closed", "assignment_event_id"),
    ("data", "ship_assignment_closed", "result_event_id"),
)
# 値 0 を「参照なし」として許す field
_ZERO_ALLOWED = {("data", "ship_assignment", "after_event_id")}
_COPIED_TABLES: tuple[tuple[str, str], ...] = (
    ("goals", "id"),
    ("goal_edges", "source_id, target_id, relation"),
    ("goal_issues", "goal_id, repository, issue_number"),
)


def move_project(src: Conn, dst: Conn, project_id: str, *, dry_run: bool = False) -> dict[str, int]:
    """src の Project を dst に複製し、件数を返す。src は変更しない。dst は 1 transaction。

    src の Project lock は dst の commit（または rollback）まで持ち続け、
    複製中に移行元へ書き込まれた分が移らないことを防ぐ。
    """
    # lock 後の文が先行 transaction の commit を読むため READ COMMITTED（REPEATABLE READ だと
    # lock を待つ文の開始時点で snapshot が固定され、待っている間の commit を読み落とす）。
    # lock を持つ間は gg の書き込みが止まるので、読む内容は動かない
    src.isolation_level = psycopg.IsolationLevel.READ_COMMITTED
    src.read_only = True
    with src.transaction():
        _lock(src, project_id)
        tables = {table: _select(src, table, project_id, order) for table, order in _COPIED_TABLES}
        events = src.execute(
            "SELECT id, goal_id, actor, event_type, payload, created_at FROM events "
            "WHERE project_id = %s ORDER BY id",
            (project_id,),
        ).fetchall()
        if not tables["goals"][1] and not events:
            raise GGError("NOT_FOUND", f"移行元に Project が無い: {project_id}")
        with dst.transaction(force_rollback=dry_run):
            _write(dst, project_id, tables, events)
    return {
        "goals": len(tables["goals"][1]),
        "edges": len(tables["goal_edges"][1]),
        "issues": len(tables["goal_issues"][1]),
        "events": len(events),
    }


def _write(
    dst: Conn,
    project_id: str,
    tables: dict[str, tuple[list[str], list[tuple[Any, ...]]]],
    events: list[tuple[Any, ...]],
) -> None:
    # 移行元と同じ DB を指すと、移行元が持つ lock を待ち続けるので待ち時間を区切る
    dst.execute(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'")
    try:
        _lock(dst, project_id)
    except psycopg.errors.LockNotAvailable as e:
        raise GGError(
            "LOCK_TIMEOUT",
            f"移行先の Project lock を {LOCK_TIMEOUT} 以内に取れない"
            "（移行先でその Project を gg が使っているか、移行元と移行先が同じ DB）",
        ) from e
    exists = dst.execute(
        "SELECT EXISTS (SELECT 1 FROM goals WHERE project_id = %(p)s) "
        "OR EXISTS (SELECT 1 FROM events WHERE project_id = %(p)s)",
        {"p": project_id},
    ).fetchone()
    if exists and exists[0]:
        raise GGError("PROJECT_EXISTS", f"移行先に同じ project_id のデータがある: {project_id}")
    for table, _ in _COPIED_TABLES:
        columns, rows = tables[table]
        if rows:
            names = ", ".join(columns)
            marks = ", ".join(["%s"] * len(columns))
            with dst.cursor() as cur:
                cur.executemany(f"INSERT INTO {table} ({names}) VALUES ({marks})", rows)
    new_ids: dict[int, int] = {}
    for old_id, goal_id, actor, event_type, payload, created_at in events:
        renumbered = _renumber(payload, new_ids, old_id)
        row = dst.execute(
            "INSERT INTO events (project_id, goal_id, actor, event_type, payload, created_at) "
            "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
            (project_id, goal_id, actor, event_type, Jsonb(renumbered), created_at),
        ).fetchone()
        assert row is not None
        new_ids[old_id] = row[0]


def _lock(conn: Conn, project_id: str) -> None:
    # docs/contract.md の「並行性」と同じ Project lock
    conn.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended('goalgraph:' || %s, 0))", (project_id,)
    )


def _select(
    conn: Conn, table: str, project_id: str, order: str
) -> tuple[list[str], list[tuple[Any, ...]]]:
    with conn.cursor() as cur:
        cur.execute(f"SELECT * FROM {table} WHERE project_id = %s ORDER BY {order}", (project_id,))
        assert cur.description is not None
        return [c.name for c in cur.description], cur.fetchall()


def _renumber(payload: Any, new_ids: dict[int, int], event_id: int) -> Any:
    """payload の Event id を new_ids で付け直した写しを返す。"""
    known = set(EVENT_ID_FIELDS)
    _reject_unknown_references(payload, (), known, event_id)
    result = json.loads(json.dumps(payload))
    for path in EVENT_ID_FIELDS:
        parent = result
        for key in path[:-1]:
            parent = parent.get(key) if isinstance(parent, dict) else None
        if not isinstance(parent, dict) or path[-1] not in parent:
            continue
        value = parent[path[-1]]
        where = f"Event {event_id} の payload.{'.'.join(path)}"
        if not isinstance(value, int) or isinstance(value, bool):
            raise GGError("EVENT_REFERENCE_INVALID", f"{where} が整数でない")
        if value == 0 and path in _ZERO_ALLOWED:
            continue
        if value not in new_ids:
            raise GGError(
                "EVENT_REFERENCE_INVALID", f"{where} が同じ Project のそれより前の Event でない"
            )
        parent[path[-1]] = new_ids[value]
    return result


def _reject_unknown_references(
    value: Any, path: tuple[str, ...], known: set[tuple[str, ...]], event_id: int
) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = (*path, key)
            is_ref = key == "blocker_resolved" or key.endswith("_event_id")
            if is_ref and child_path not in known:
                raise GGError(
                    "EVENT_REFERENCE_INVALID",
                    f"Event {event_id} の payload.{'.'.join(child_path)} は"
                    "付け直せる field の表に無い",
                )
            _reject_unknown_references(child, child_path, known, event_id)
    elif isinstance(value, list):
        for item in value:
            _reject_unknown_references(item, (*path, "[]"), known, event_id)


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> Any:
        raise GGError("USAGE", message)


def _conninfo(name: str, tool_root: Path) -> str:
    database = None if name == DEFAULT else name
    resolved = connection.resolve(database, tool_root, {})
    if not resolved.strip_pg:
        raise GGError(
            "DATABASE_NOT_CONFIGURED",
            f"{connection.env_file_name(database)} に GG_DB_* が無い（PG* の fallback は使わない）",
        )
    return resolved.conninfo


def run(argv: Sequence[str]) -> tuple[int, dict[str, Any]]:
    try:
        parser = _Parser(prog="python -m goalgraph.move", description=__doc__)
        parser.add_argument("--project", required=True)
        parser.add_argument("--to", required=True)
        parser.add_argument("--from", dest="source", default=DEFAULT)
        parser.add_argument("--dry-run", action="store_true")
        args = parser.parse_args(list(argv))
        project_id = validate_project_id(args.project)
        for name in (args.source, args.to):
            if not _NAME.fullmatch(name):
                raise GGError("USAGE", f"--from / --to は default か {_NAME.pattern}")
        if args.source == args.to:
            raise GGError("USAGE", "--from と --to が同じ")
        root = Path.cwd()
        src_info, dst_info = _conninfo(args.source, root), _conninfo(args.to, root)
        try:
            src, dst = psycopg.connect(src_info), psycopg.connect(dst_info)
        except psycopg.OperationalError as e:
            raise GGError("DB_UNAVAILABLE", f"DB に接続できない: {e}") from e
        with src, dst:
            counts = move_project(src, dst, project_id, dry_run=args.dry_run)
        meta = {"project_id": project_id, "from": args.source, "to": args.to}
        return 0, {**meta, "dry_run": args.dry_run, **counts}
    except GGError as e:
        return (2 if e.code == "USAGE" else 1), e.to_json()
    except psycopg.Error as e:
        return 1, GGError("DB_ERROR", str(e).strip(), sqlstate=e.sqlstate).to_json()


def main(argv: Sequence[str] | None = None) -> int:
    code, output = run(sys.argv[1:] if argv is None else argv)
    print(json.dumps(output, ensure_ascii=False, default=str))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
