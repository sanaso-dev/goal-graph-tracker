from datetime import UTC, datetime
from typing import Any

from goalgraph.domain import (
    Edge,
    Goal,
    VersionChange,
    next_goal_id,
    rank_candidates,
    ready_goals,
    reconstruct_base,
)


def test_next_goal_id_compares_numbers_not_strings() -> None:
    assert next_goal_id([]) == "GOAL-001"
    assert next_goal_id(["GOAL-999", "GOAL-010"]) == "GOAL-1000"
    assert next_goal_id(["GOAL-1000", "GOAL-999"]) == "GOAL-1001"


def test_reconstruct_base_rewinds_changes() -> None:
    current = {"title": "c", "priority": "P0", "status": "open", "version": 3, "updated_at": "t"}
    history = [
        VersionChange(2, {"title": {"from": "a", "to": "b"}}),
        VersionChange(
            3, {"title": {"from": "b", "to": "c"}, "priority": {"from": "P2", "to": "P0"}}
        ),
    ]

    base, reason = reconstruct_base(current, history, 1)

    assert reason is None
    assert base == {"title": "a", "priority": "P2", "status": "open", "version": 1}


def test_reconstruct_base_refuses_when_history_has_gap() -> None:
    current = {"title": "c", "version": 3}

    base, reason = reconstruct_base(current, [VersionChange(3, {})], 1)

    assert base is None
    assert reason is not None and "2" in reason


def test_rank_candidates_compares_goal_numbers() -> None:
    candidates: list[dict[str, Any]] = [
        {"goal_id": goal_id, "priority": "P2", "issues": [], "hints": []}
        for goal_id in ("GOAL-1000", "GOAL-999")
    ]

    ranked = rank_candidates(candidates)

    assert [c["goal_id"] for c in ranked] == ["GOAL-999", "GOAL-1000"]


def _goal(goal_id: str, status: str, kind: str = "mini") -> Goal:
    now = datetime.now(UTC)
    return Goal("p", goal_id, kind, goal_id, "", "", status, "P2", 1, now, now)


def test_ready_goals_does_not_wait_for_cancelled_target() -> None:
    """cancelled な Goal は Edge を持たない不変条件が破れていても、source を待たせ続けない。"""
    goals = {
        g.id: g
        for g in (
            _goal("GOAL-001", "open", "root"),
            _goal("GOAL-002", "open"),
            _goal("GOAL-003", "cancelled"),
        )
    }
    edges = [
        Edge("GOAL-001", "GOAL-002", "requires"),
        Edge("GOAL-002", "GOAL-003", "blocked_by"),
    ]

    assert [g.id for g in ready_goals(goals, edges)] == ["GOAL-002"]


def test_rank_candidates_does_not_modify_input() -> None:
    candidates: list[dict[str, Any]] = [
        {"goal_id": "GOAL-002", "priority": "P2", "issues": [], "hints": []}
    ]

    rank_candidates(candidates)

    assert "reason" not in candidates[0]
