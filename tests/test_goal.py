from collections.abc import Callable
from typing import Any

import pytest

from tests.conftest import GG, Result


def add_root(gg: GG) -> dict[str, Any]:
    goal: dict[str, Any] = gg(
        "goal", "add", "--kind", "root", "--title", "ログインできる", "--acceptance", "E2E 通過"
    )["goal"]
    return goal


def test_root_and_mini_goals_are_created_with_requires_edge(gg: GG) -> None:
    root = add_root(gg)
    mini = gg("goal", "add", "--title", "認証 API が動く", "--acceptance", "curl で 200")["goal"]

    assert (root["id"], root["kind"], root["status"], root["version"]) == (
        "GOAL-001",
        "root",
        "open",
        1,
    )
    assert (mini["id"], mini["kind"], mini["acceptance_criteria"]) == (
        "GOAL-002",
        "mini",
        "curl で 200",
    )
    view = gg("show", "GOAL-001")
    assert [g["id"] for g in view["requires"]] == ["GOAL-002"]


def test_second_root_is_rejected(gg: GG, run: Callable[..., Result]) -> None:
    add_root(gg)

    code, out = run("goal", "add", "--kind", "root", "--title", "別の Root")

    assert (code, out["error"], out["root_id"]) == (1, "ROOT_EXISTS", "GOAL-001")


def test_mini_requires_root(run: Callable[..., Result]) -> None:
    code, out = run("goal", "add", "--title", "mini")

    assert (code, out["error"]) == (1, "ROOT_MISSING")


def test_goal_show_root_and_list(gg: GG) -> None:
    add_root(gg)
    gg("goal", "add", "--title", "A", "--priority", "P0")

    assert gg("goal", "show", "--root")["goal"]["id"] == "GOAL-001"
    minis = gg("goal", "list", "--kind", "mini")["goals"]
    assert [(g["id"], g["priority"]) for g in minis] == [("GOAL-002", "P0")]


def test_unknown_goal_is_not_found(run: Callable[..., Result]) -> None:
    code, out = run("goal", "show", "GOAL-999")

    assert (code, out["error"]) == (1, "NOT_FOUND")


def test_update_bumps_version_and_records_changes(gg: GG) -> None:
    add_root(gg)

    out = gg(
        "goal",
        "update",
        "GOAL-001",
        "--expect-version",
        "1",
        "--priority",
        "P1",
        "--reason",
        "締切が近い",
    )

    assert (out["goal"]["priority"], out["goal"]["version"], out["changed"]) == ("P1", 2, True)
    event = gg("log", "list", "GOAL-001", "--type", "updated")["events"][0]
    assert event["payload"] == {
        "from_version": 1,
        "to_version": 2,
        "changes": {"priority": {"from": "P2", "to": "P1"}},
        "reason": "締切が近い",
    }


def test_update_without_change_keeps_version(gg: GG) -> None:
    add_root(gg)

    out = gg("goal", "update", "GOAL-001", "--expect-version", "1", "--priority", "P2")

    assert (out["goal"]["version"], out["changed"]) == (1, False)


def test_stale_version_is_rejected_with_current_proposed_and_base(
    gg: GG, run: Callable[..., Result]
) -> None:
    add_root(gg)
    gg("goal", "update", "GOAL-001", "--expect-version", "1", "--title", "v2 title")

    code, out = run("goal", "update", "GOAL-001", "--expect-version", "1", "--priority", "P0")

    assert (code, out["error"]) == (1, "VERSION_CONFLICT")
    assert (out["expected_version"], out["actual_version"]) == (1, 2)
    assert out["current"]["title"] == "v2 title"
    assert out["proposed"] == {"priority": "P0"}
    assert out["base"]["title"] == "ログインできる"
    assert out["base"]["version"] == 1
    assert "updated_at" not in out["base"]
    assert gg("goal", "show", "GOAL-001")["goal"]["priority"] == "P2"


def test_future_version_has_no_base(gg: GG, run: Callable[..., Result]) -> None:
    add_root(gg)

    code, out = run("goal", "update", "GOAL-001", "--expect-version", "5", "--title", "x")

    assert out["error"] == "VERSION_CONFLICT"
    assert out["base"] is None
    assert "base_unavailable_reason" in out


def test_goal_already_implemented_can_be_verified_without_issues(gg: GG) -> None:
    add_root(gg)
    gg("goal", "add", "--title", "API が動く", "--acceptance", "pytest 通過")

    out = gg(
        "goal",
        "verify",
        "GOAL-002",
        "--expect-version",
        "1",
        "--evidence",
        "pytest 通過",
        "--method",
        "pytest",
        "--repository",
        "github.com/o/r",
        "--commit",
        "abc123",
    )

    assert (out["goal"]["status"], out["goal"]["version"]) == ("verified", 2)
    payload = gg("log", "list", "GOAL-002", "--type", "verified")["events"][0]["payload"]
    assert payload["evidence"] == "pytest 通過"
    assert payload["method"] == "pytest"
    assert (payload["repository"], payload["commit"]) == ("github.com/o/r", "abc123")
    assert payload["changes"] == {"status": {"from": "open", "to": "verified"}}


def test_verify_without_commit_records_git_revision(gg: GG) -> None:
    add_root(gg)

    gg("goal", "verify", "GOAL-001", "--expect-version", "1", "--evidence", "ok")

    payload = gg("log", "list", "GOAL-001", "--type", "verified")["events"][0]["payload"]
    assert isinstance(payload["commit"], str) and len(payload["commit"]) == 40
    assert isinstance(payload["worktree_dirty"], bool)


def test_parent_cannot_be_verified_before_requirements(gg: GG, run: Callable[..., Result]) -> None:
    add_root(gg)
    gg("goal", "add", "--title", "A")

    code, out = run("goal", "verify", "GOAL-001", "--expect-version", "1", "--evidence", "x")

    assert (code, out["error"], out["unmet_goal_ids"]) == (1, "UNMET_REQUIREMENTS", ["GOAL-002"])


def test_blocked_by_does_not_gate_verify(gg: GG) -> None:
    add_root(gg)
    gg("goal", "add", "--title", "A", "--acceptance", "a")
    gg("goal", "add", "--title", "B")
    gg("edge", "add", "GOAL-002", "GOAL-003", "--relation", "blocked_by")

    out = gg("goal", "verify", "GOAL-002", "--expect-version", "1", "--evidence", "x")

    assert out["goal"]["status"] == "verified"


def test_invalidated_goal_returns_to_open_and_cascades_to_verified_parents(gg: GG) -> None:
    add_root(gg)
    gg("goal", "add", "--title", "A", "--acceptance", "a")
    gg("goal", "add", "--title", "A-1", "--parent", "GOAL-002", "--acceptance", "a-1")
    gg("goal", "verify", "GOAL-003", "--expect-version", "1", "--evidence", "x")
    gg("goal", "verify", "GOAL-002", "--expect-version", "1", "--evidence", "x")
    gg("goal", "verify", "GOAL-001", "--expect-version", "1", "--evidence", "x")

    out = gg(
        "goal",
        "invalidate",
        "GOAL-003",
        "--expect-version",
        "2",
        "--reason",
        "認証コード変更で test 失敗",
    )

    assert out["goal"]["status"] == "open"
    assert out["invalidated"] == ["GOAL-001", "GOAL-002"]
    statuses = {g["id"]: g["status"] for g in gg("goal", "list")["goals"]}
    assert statuses == {"GOAL-001": "open", "GOAL-002": "open", "GOAL-003": "open"}
    own = gg("log", "list", "GOAL-003", "--type", "invalidated")["events"][0]["payload"]
    assert own["reason"] == "認証コード変更で test 失敗"
    parent = gg("log", "list", "GOAL-002", "--type", "invalidated")["events"][0]["payload"]
    assert parent["cause_goal_id"] == "GOAL-003"


def test_adding_open_requirement_to_verified_goal_invalidates_it(gg: GG) -> None:
    add_root(gg)
    gg("goal", "verify", "GOAL-001", "--expect-version", "1", "--evidence", "x")

    out = gg("goal", "add", "--title", "見落としていた条件")

    assert out["invalidated"] == ["GOAL-001"]
    assert gg("goal", "show", "GOAL-001")["goal"]["status"] == "open"


def test_invalidate_only_from_verified(gg: GG, run: Callable[..., Result]) -> None:
    add_root(gg)

    code, out = run("goal", "invalidate", "GOAL-001", "--expect-version", "1", "--reason", "x")

    assert (code, out["error"]) == (1, "INVALID_TRANSITION")


def test_acceptance_of_verified_goal_cannot_change(gg: GG, run: Callable[..., Result]) -> None:
    add_root(gg)
    gg("goal", "verify", "GOAL-001", "--expect-version", "1", "--evidence", "x")

    code, out = run("goal", "update", "GOAL-001", "--expect-version", "2", "--acceptance", "new")

    assert (code, out["error"]) == (1, "INVALID_TRANSITION")


@pytest.mark.parametrize("option", ["--title", "--description"])
def test_meaning_of_verified_goal_cannot_change(
    gg: GG, run: Callable[..., Result], option: str
) -> None:
    add_root(gg)
    gg("goal", "verify", "GOAL-001", "--expect-version", "1", "--evidence", "x")

    code, out = run("goal", "update", "GOAL-001", "--expect-version", "2", option, "決済できる")

    assert (code, out["error"]) == (1, "INVALID_TRANSITION")
    assert gg("goal", "show", "GOAL-001")["goal"]["title"] == "ログインできる"


def test_priority_of_verified_goal_can_change(gg: GG) -> None:
    add_root(gg)
    gg("goal", "verify", "GOAL-001", "--expect-version", "1", "--evidence", "x")

    out = gg("goal", "update", "GOAL-001", "--expect-version", "2", "--priority", "P0")

    assert (out["goal"]["status"], out["goal"]["priority"]) == ("verified", "P0")


def test_goal_without_acceptance_cannot_be_verified(gg: GG, run: Callable[..., Result]) -> None:
    gg("goal", "add", "--kind", "root", "--title", "root")

    code, out = run("goal", "verify", "GOAL-001", "--expect-version", "1", "--evidence", "x")

    assert (code, out["error"]) == (1, "INVALID_TRANSITION")
    assert gg("goal", "show", "GOAL-001")["goal"]["status"] == "open"


@pytest.mark.parametrize("evidence", ["", "  \n"])
def test_blank_evidence_is_usage_error(gg: GG, run: Callable[..., Result], evidence: str) -> None:
    add_root(gg)

    code, out = run("goal", "verify", "GOAL-001", "--expect-version", "1", "--evidence", evidence)

    assert (code, out["error"]) == (2, "USAGE")
    assert gg("goal", "show", "GOAL-001")["goal"]["status"] == "open"


def test_cancel_removes_edges_and_records_reason(gg: GG) -> None:
    add_root(gg)
    gg("goal", "add", "--title", "A")
    gg("goal", "add", "--title", "B")
    gg("edge", "add", "GOAL-002", "GOAL-003", "--relation", "blocked_by")

    out = gg("goal", "cancel", "GOAL-003", "--expect-version", "1", "--reason", "不要になった")

    assert out["goal"]["status"] == "cancelled"
    assert len(out["removed_edges"]) == 2
    assert gg("edge", "list", "GOAL-003")["edges"] == []
    assert (
        gg("log", "list", "GOAL-003", "--type", "updated")["events"][0]["payload"]["reason"]
        == "不要になった"
    )


def test_cancel_that_orphans_children_is_rejected(gg: GG, run: Callable[..., Result]) -> None:
    add_root(gg)
    gg("goal", "add", "--title", "A")
    gg("goal", "add", "--title", "A-1", "--parent", "GOAL-002")

    code, out = run("goal", "cancel", "GOAL-002", "--expect-version", "1", "--reason", "x")

    assert (code, out["error"], out["orphan_goal_ids"]) == (1, "ORPHAN", ["GOAL-003"])


def test_root_cannot_be_cancelled(gg: GG, run: Callable[..., Result]) -> None:
    add_root(gg)

    code, out = run("goal", "cancel", "GOAL-001", "--expect-version", "1", "--reason", "x")

    assert (code, out["error"]) == (1, "INVALID_TRANSITION")


def test_cancelled_goal_cannot_be_updated_and_can_be_reopened(
    gg: GG, run: Callable[..., Result]
) -> None:
    add_root(gg)
    gg("goal", "add", "--title", "A")
    gg("goal", "cancel", "GOAL-002", "--expect-version", "1", "--reason", "x")

    code, out = run("goal", "update", "GOAL-002", "--expect-version", "2", "--title", "y")
    assert (code, out["error"]) == (1, "INVALID_TRANSITION")

    out = gg("goal", "reopen", "GOAL-002", "--expect-version", "2", "--reason", "必要だった")
    assert out["goal"]["status"] == "open"
    assert [g["id"] for g in gg("show", "GOAL-002")["required_by"]] == ["GOAL-001"]
