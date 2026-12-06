"""PostgreSQL へのアクセス。SQL はすべてこの module に置き、パラメータ化する。

transaction の境界は呼び出し側（cli）が持つ。ここでは commit しない。
"""

from collections.abc import Mapping
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from goalgraph.domain import Edge, Goal, IssueLink, IssueRef, VersionChange
from goalgraph.errors import GGError

Conn = psycopg.Connection[tuple[Any, ...]]

_GOAL_COLUMNS = (
    "project_id, id, kind, title, description, acceptance_criteria, status, priority, version, "
    "created_at, updated_at"
)
_EVENT_COLUMNS = "id, project_id, goal_id, actor, event_type, payload, created_at"


def lock_project(conn: Conn, project_id: str) -> None:
    """Project 単位の transaction advisory lock。transaction 終了で解放される。"""
    conn.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ("goalgraph:" + project_id,)
    )


def load_goals(conn: Conn, project_id: str) -> dict[str, Goal]:
    rows = conn.execute(
        f"SELECT {_GOAL_COLUMNS} FROM goals WHERE project_id = %s ORDER BY id", (project_id,)
    ).fetchall()
    return {row[1]: Goal(*row) for row in rows}


def load_edges(conn: Conn, project_id: str) -> list[Edge]:
    rows = conn.execute(
        "SELECT source_id, target_id, relation FROM goal_edges WHERE project_id = %s "
        "ORDER BY source_id, target_id, relation",
        (project_id,),
    ).fetchall()
    return [Edge(*row) for row in rows]


def get_goal(conn: Conn, project_id: str, goal_id: str) -> Goal:
    row = conn.execute(
        f"SELECT {_GOAL_COLUMNS} FROM goals WHERE project_id = %s AND id = %s",
        (project_id, goal_id),
    ).fetchone()
    if row is None:
        raise GGError("NOT_FOUND", f"Goal が存在しない: {goal_id}", goal_id=goal_id)
    return Goal(*row)


def get_root(conn: Conn, project_id: str) -> Goal | None:
    row = conn.execute(
        f"SELECT {_GOAL_COLUMNS} FROM goals WHERE project_id = %s AND kind = 'root'",
        (project_id,),
    ).fetchone()
    return None if row is None else Goal(*row)


def insert_goal(conn: Conn, project_id: str, goal_id: str, fields: Mapping[str, Any]) -> Goal:
    row = conn.execute(
        "INSERT INTO goals (project_id, id, kind, title, description, acceptance_criteria, "
        "priority) VALUES (%s, %s, %s, %s, %s, %s, %s) "
        f"RETURNING {_GOAL_COLUMNS}",
        (
            project_id,
            goal_id,
            fields["kind"],
            fields["title"],
            fields["description"],
            fields["acceptance_criteria"],
            fields["priority"],
        ),
    ).fetchone()
    assert row is not None
    return Goal(*row)


_UPDATABLE = frozenset({"title", "description", "acceptance_criteria", "priority", "status"})


def update_goal(
    conn: Conn, project_id: str, goal_id: str, expected_version: int, fields: Mapping[str, Any]
) -> Goal | None:
    """version が一致したときだけ更新し version を 1 増やす。不一致なら None。"""
    unknown = set(fields) - _UPDATABLE
    if unknown:
        raise ValueError(f"更新できない field: {sorted(unknown)}")
    assignments = "".join(f"{name} = %s, " for name in fields)
    row = conn.execute(
        f"UPDATE goals SET {assignments}version = version + 1, updated_at = now() "
        f"WHERE project_id = %s AND id = %s AND version = %s RETURNING {_GOAL_COLUMNS}",
        (*fields.values(), project_id, goal_id, expected_version),
    ).fetchone()
    return None if row is None else Goal(*row)


def insert_edge(conn: Conn, project_id: str, edge: Edge) -> bool:
    cur = conn.execute(
        "INSERT INTO goal_edges (project_id, source_id, target_id, relation) "
        "VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING",
        (project_id, edge.source_id, edge.target_id, edge.relation),
    )
    return cur.rowcount == 1


def delete_edge(conn: Conn, project_id: str, edge: Edge) -> bool:
    cur = conn.execute(
        "DELETE FROM goal_edges WHERE project_id = %s AND source_id = %s AND target_id = %s "
        "AND relation = %s",
        (project_id, edge.source_id, edge.target_id, edge.relation),
    )
    return cur.rowcount == 1


def insert_event(
    conn: Conn,
    project_id: str,
    goal_id: str | None,
    actor: str,
    event_type: str,
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    row = conn.execute(
        "INSERT INTO events (project_id, goal_id, actor, event_type, payload) "
        f"VALUES (%s, %s, %s, %s, %s) RETURNING {_EVENT_COLUMNS}",
        (project_id, goal_id, actor, event_type, Jsonb(dict(payload))),
    ).fetchone()
    assert row is not None
    return _event_json(row)


def list_events(
    conn: Conn, project_id: str, goal_id: str | None, event_type: str | None, limit: int
) -> list[dict[str, Any]]:
    """新しい順に返す。"""
    rows = conn.execute(
        f"SELECT {_EVENT_COLUMNS} FROM events WHERE project_id = %s "
        "AND (%s::text IS NULL OR goal_id = %s) AND (%s::text IS NULL OR event_type = %s) "
        "ORDER BY id DESC LIMIT %s",
        (project_id, goal_id, goal_id, event_type, event_type, limit),
    ).fetchall()
    return [_event_json(row) for row in rows]


def project_level_events(
    conn: Conn, project_id: str, event_type: str, limit: int
) -> list[dict[str, Any]]:
    """goal_id が null の Event を新しい順に返す。"""
    rows = conn.execute(
        f"SELECT {_EVENT_COLUMNS} FROM events WHERE project_id = %s AND goal_id IS NULL "
        "AND event_type = %s ORDER BY id DESC LIMIT %s",
        (project_id, event_type, limit),
    ).fetchall()
    return [_event_json(row) for row in rows]


def event_exists(conn: Conn, project_id: str, event_id: int) -> bool:
    row = conn.execute(
        "SELECT 1 FROM events WHERE project_id = %s AND id = %s", (project_id, event_id)
    ).fetchone()
    return row is not None


def blocker_events(conn: Conn, project_id: str) -> list[dict[str, Any]]:
    """`data` に blocker か blocker_resolved を持つ Event を新しい順に全件返す（上限なし）。"""
    rows = conn.execute(
        f"SELECT {_EVENT_COLUMNS} FROM events WHERE project_id = %s "
        "AND jsonb_typeof(payload->'data') = 'object' "
        "AND (payload->'data' ? 'blocker' OR payload->'data' ? 'blocker_resolved') "
        "ORDER BY id DESC",
        (project_id,),
    ).fetchall()
    return [_event_json(row) for row in rows]


def recent_events_by_goal(
    conn: Conn, project_id: str, goal_ids: list[str], event_type: str, limit: int
) -> dict[str, list[dict[str, Any]]]:
    """Goal ごとに新しい順で最大 limit 件の Event を返す（1 query）。"""
    rows = conn.execute(
        f"SELECT {_EVENT_COLUMNS} FROM ("
        f"SELECT {_EVENT_COLUMNS}, "
        "row_number() OVER (PARTITION BY goal_id ORDER BY id DESC) AS rank FROM events "
        "WHERE project_id = %s AND goal_id = ANY(%s) AND event_type = %s"
        ") ranked WHERE rank <= %s ORDER BY goal_id, id DESC",
        (project_id, goal_ids, event_type, limit),
    ).fetchall()
    result: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        event = _event_json(row)
        result.setdefault(event["goal_id"], []).append(event)
    return result


def version_history(conn: Conn, project_id: str, goal_id: str) -> list[VersionChange]:
    rows = conn.execute(
        "SELECT (payload->>'to_version')::int, payload->'changes' FROM events "
        "WHERE project_id = %s AND goal_id = %s AND payload ? 'to_version' "
        "AND jsonb_typeof(payload->'changes') = 'object' ORDER BY id",
        (project_id, goal_id),
    ).fetchall()
    return [VersionChange(to_version=row[0], changes=row[1]) for row in rows]


def _event_json(row: tuple[Any, ...]) -> dict[str, Any]:
    event_id, project_id, goal_id, actor, event_type, payload, created_at = row
    return {
        "id": event_id,
        "project_id": project_id,
        "goal_id": goal_id,
        "actor": actor,
        "event_type": event_type,
        "payload": payload,
        "created_at": created_at.isoformat(),
    }


def load_links(conn: Conn, project_id: str, goal_id: str | None = None) -> list[IssueLink]:
    rows = conn.execute(
        "SELECT goal_id, repository, issue_number, relation FROM goal_issues "
        "WHERE project_id = %s AND (%s::text IS NULL OR goal_id = %s) "
        "ORDER BY goal_id, repository, issue_number",
        (project_id, goal_id, goal_id),
    ).fetchall()
    return [_link(*row) for row in rows]


def get_link(conn: Conn, project_id: str, goal_id: str, issue: IssueRef) -> IssueLink | None:
    row = conn.execute(
        "SELECT goal_id, repository, issue_number, relation FROM goal_issues "
        "WHERE project_id = %s AND goal_id = %s AND repository = %s AND issue_number = %s",
        (project_id, goal_id, issue.repository, issue.number),
    ).fetchone()
    return None if row is None else _link(*row)


def upsert_link(conn: Conn, project_id: str, link: IssueLink) -> None:
    conn.execute(
        "INSERT INTO goal_issues (project_id, goal_id, repository, issue_number, relation) "
        "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (project_id, goal_id, repository, issue_number) "
        "DO UPDATE SET relation = EXCLUDED.relation",
        (project_id, link.goal_id, link.issue.repository, link.issue.number, link.relation),
    )


def delete_link(conn: Conn, project_id: str, link: IssueLink) -> None:
    conn.execute(
        "DELETE FROM goal_issues "
        "WHERE project_id = %s AND goal_id = %s AND repository = %s AND issue_number = %s",
        (project_id, link.goal_id, link.issue.repository, link.issue.number),
    )


def _link(goal_id: str, repository: str, number: int, relation: str) -> IssueLink:
    host, owner, repo = repository.split("/")
    return IssueLink(goal_id, IssueRef(host, owner, repo, number), relation)
