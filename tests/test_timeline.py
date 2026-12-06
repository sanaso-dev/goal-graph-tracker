import uuid
from collections.abc import Callable
from typing import Any

import psycopg
import pytest

from goalgraph import cli
from tests.conftest import GG, TEST_DATABASE_URL, Result


def test_fact_hint_decision_result_are_recorded_and_listed_newest_first(gg: GG) -> None:
    gg("goal", "add", "--kind", "root", "--title", "root")
    for log_type in ("fact", "hint", "decision", "result"):
        gg("log", "add", "GOAL-001", "--type", log_type, "--message", f"{log_type} msg")

    events = gg("log", "list", "GOAL-001", "--limit", "4")["events"]

    assert [e["event_type"] for e in events] == ["result", "decision", "hint", "fact"]
    assert events[0]["payload"] == {"message": "result msg"}
    assert events[0]["actor"] == "tester"


def test_project_level_log_and_structured_data(gg: GG) -> None:
    out = gg(
        "log",
        "add",
        "--type",
        "hint",
        "--message",
        "既存認証基盤を使う",
        "--data",
        '{"source": "human"}',
    )

    assert out["event"]["goal_id"] is None
    assert out["event"]["payload"]["data"] == {"source": "human"}


def test_invalid_log_data_is_usage_error(run: Callable[..., Result]) -> None:
    code, out = run("log", "add", "--type", "fact", "--message", "m", "--data", "[1]")

    assert (code, out["error"]) == (2, "USAGE")


def test_created_event_holds_snapshot(gg: GG) -> None:
    gg("goal", "add", "--kind", "root", "--title", "root", "--acceptance", "E2E 通過")

    event = gg("log", "list", "GOAL-001", "--type", "created")["events"][0]

    assert event["payload"]["version"] == 1
    assert event["payload"]["snapshot"]["acceptance_criteria"] == "E2E 通過"


def test_events_are_append_only(gg: GG, db_conn: psycopg.Connection[tuple[Any, ...]]) -> None:
    gg("log", "add", "--type", "fact", "--message", "m")

    with pytest.raises(psycopg.errors.RaiseException):
        db_conn.execute("UPDATE events SET actor = 'x'")


def test_new_session_resumes_from_db_state(gg: GG) -> None:
    """別 Session（別 actor・別 process 相当）から Goal Graph と判断の経緯を取得できる。"""
    gg("goal", "add", "--kind", "root", "--title", "root", actor="session-1")
    gg(
        "log",
        "add",
        "GOAL-001",
        "--type",
        "decision",
        "--message",
        "SQLite を使わない",
        actor="session-1",
    )

    view = gg("show", actor="session-2")
    decisions = gg("log", "list", "GOAL-001", "--type", "decision", actor="session-2")["events"]

    assert view["root"]["id"] == "GOAL-001"
    assert (decisions[0]["actor"], decisions[0]["payload"]["message"]) == (
        "session-1",
        "SQLite を使わない",
    )


# ---- blockers ----


def _blocker(gg: GG, goal_id: str | None, needs: str) -> int:
    target = [goal_id] if goal_id else []
    data = f'{{"blocker": {{"kind": "human_decision", "needs": "{needs}"}}}}'
    out = gg(
        "log", "add", *target, "--type", "fact", "--message", f"Blocker: {needs}", "--data", data
    )
    event_id: int = out["event"]["id"]
    return event_id


def _resolve(gg: GG, goal_id: str | None, blocker_id: int) -> None:
    target = [goal_id] if goal_id else []
    data = f'{{"blocker_resolved": {blocker_id}}}'
    gg("log", "add", *target, "--type", "decision", "--message", "判断", "--data", data)


def test_blockers_lists_unresolved_blockers_regardless_of_age(gg: GG) -> None:
    gg("goal", "add", "--kind", "root", "--title", "root")
    gg("goal", "add", "--title", "A")
    old = _blocker(gg, "GOAL-002", "古い判断")
    resolved = _blocker(gg, "GOAL-002", "解消済み")
    project = _blocker(gg, None, "権限")
    _resolve(gg, "GOAL-002", resolved)
    for i in range(60):  # log list の既定の上限（50）より多くの Event を後から積む
        gg("log", "add", "GOAL-002", "--type", "fact", "--message", f"fact {i}")

    blockers = gg("blockers")["blockers"]

    assert [b["id"] for b in blockers] == [project, old]
    assert blockers[1]["payload"]["data"]["blocker"]["needs"] == "古い判断"


def test_blockers_of_goal_include_project_blockers_and_resolution_recorded_elsewhere(
    gg: GG,
) -> None:
    gg("goal", "add", "--kind", "root", "--title", "root")
    gg("goal", "add", "--title", "A")
    gg("goal", "add", "--title", "B")
    a = _blocker(gg, "GOAL-002", "A の判断")
    b = _blocker(gg, "GOAL-003", "B の判断")
    project = _blocker(gg, None, "Project 全体")
    _resolve(gg, None, a)  # ID を付けずに解消を記録しても解消扱い

    assert [x["id"] for x in gg("blockers", "GOAL-002")["blockers"]] == [project]
    assert [x["id"] for x in gg("blockers", "GOAL-003")["blockers"]] == [project, b]


def test_blockers_ignores_facts_without_blocker_data(gg: GG) -> None:
    gg("log", "add", "--type", "fact", "--message", "m", "--data", '{"next_stage": {}}')
    gg("log", "add", "--type", "hint", "--message", "m", "--data", '{"blocker": "x"}')

    assert gg("blockers")["blockers"] == []


def test_blockers_of_unknown_goal_is_not_found(run: Callable[..., Result]) -> None:
    code, out = run("blockers", "GOAL-999")

    assert (code, out["error"]) == (1, "NOT_FOUND")


def _resolve_result(run: Callable[..., Result], ref: str) -> Result:
    data = f'{{"blocker_resolved": {ref}}}'
    return run("log", "add", "--type", "decision", "--message", "判断", "--data", data)


def _event_count(gg: GG) -> int:
    return len(gg("log", "list", "--limit", "1000")["events"])


@pytest.mark.parametrize("ref", ['"1"', "true", "1.5", "null"])
def test_resolution_ref_must_be_integer(gg: GG, run: Callable[..., Result], ref: str) -> None:
    _blocker(gg, None, "x")

    code, out = _resolve_result(run, ref)

    assert (code, out["error"]) == (2, "USAGE")
    assert _event_count(gg) == 1


def test_resolution_of_missing_or_future_event_is_not_found(
    gg: GG, run: Callable[..., Result]
) -> None:
    blocker = _blocker(gg, None, "x")

    code, out = _resolve_result(run, str(blocker + 1000))  # 後から記録される id も指せない

    assert (code, out["error"]) == (1, "NOT_FOUND")
    assert _event_count(gg) == 1


def test_resolution_of_other_project_blocker_is_not_found(
    gg: GG, run: Callable[..., Result]
) -> None:
    other = cli.run(
        [
            "log", "add", "--type", "fact", "--message", "m",
            "--data", '{"blocker": {"kind": "external"}}',
            "--project", f"other-{uuid.uuid4().hex[:12]}", "--actor", "tester",
        ],
        TEST_DATABASE_URL,
    )[1]["event"]["id"]  # fmt: skip

    code, out = _resolve_result(run, str(other))

    assert (code, out["error"]) == (1, "NOT_FOUND")
    assert _event_count(gg) == 0


def test_resolution_of_non_blocker_event_is_usage(gg: GG, run: Callable[..., Result]) -> None:
    fact = gg("log", "add", "--type", "fact", "--message", "ただの fact")["event"]["id"]
    hint = gg("log", "add", "--type", "hint", "--message", "m", "--data", '{"blocker": "x"}')[
        "event"
    ]["id"]

    for ref in (fact, hint):
        code, out = _resolve_result(run, str(ref))
        assert (code, out["error"]) == (2, "USAGE")
    assert _event_count(gg) == 2


def test_resolution_of_resolved_blocker_is_usage(gg: GG, run: Callable[..., Result]) -> None:
    blocker = _blocker(gg, None, "x")
    _resolve(gg, None, blocker)

    code, out = _resolve_result(run, str(blocker))

    assert (code, out["error"]) == (2, "USAGE")
    assert _event_count(gg) == 2
