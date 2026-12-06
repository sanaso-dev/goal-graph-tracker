"""gg brief: Root モードの状態の復元を 1 回で読む（docs/contract.md の「brief」）。"""

from tests.conftest import GG


def _blocker(gg: GG, goal_id: str | None, needs: str) -> int:
    target = [goal_id] if goal_id else []
    data = f'{{"blocker": {{"kind": "human_decision", "needs": "{needs}"}}}}'
    out = gg(
        "log", "add", *target, "--type", "fact", "--message", f"Blocker: {needs}", "--data", data
    )
    event_id: int = out["event"]["id"]
    return event_id


def test_brief_without_root_returns_null_root(gg: GG) -> None:
    out = gg("brief")

    assert out["root"] is None
    assert (out["goals"], out["ready"], out["blockers"], out["recent"]) == ([], [], [], [])
    assert out["root_verifiable"] is False


def test_brief_summarizes_goals_and_ready(gg: GG) -> None:
    gg("goal", "add", "--kind", "root", "--title", "root", "--acceptance", "E2E 通過")
    gg("goal", "add", "--title", "A", "--priority", "P1")
    gg("goal", "add", "--title", "B")
    gg("goal", "add", "--title", "C")
    gg("edge", "add", "GOAL-003", "GOAL-002", "--relation", "blocked_by")
    gg("goal", "cancel", "GOAL-004", "--expect-version", "1", "--reason", "不要")

    out = gg("brief")

    assert out["root"]["acceptance_criteria"] == "E2E 通過"
    assert out["goals"][1] == {
        "id": "GOAL-002", "kind": "mini", "title": "A", "status": "open",
        "priority": "P1", "version": 1,
    }  # fmt: skip
    assert {"source_id": "GOAL-003", "target_id": "GOAL-002", "relation": "blocked_by"} in out[
        "edges"
    ]
    assert out["progress"] == {"open": 2, "verified": 0, "cancelled": 1}
    assert [r["id"] for r in out["ready"]] == ["GOAL-002"]
    assert out["root_verifiable"] is False
    assert "empty_reason" not in out


def test_brief_keeps_old_blockers_and_marks_ready_goals(gg: GG) -> None:
    gg("goal", "add", "--kind", "root", "--title", "root")
    gg("goal", "add", "--title", "A")
    gg("goal", "add", "--title", "B")
    a = _blocker(gg, "GOAL-002", "A の判断")
    resolved = _blocker(gg, "GOAL-003", "解消済み")
    project = _blocker(gg, None, "権限")
    gg("log", "add", "--type", "decision", "--message", "判断",
       "--data", f'{{"blocker_resolved": {resolved}}}')  # fmt: skip
    for i in range(30):  # recent の上限（20）より多くの Event を後から積む
        gg("log", "add", "GOAL-002", "--type", "fact", "--message", f"fact {i}")

    out = gg("brief")

    assert [b["id"] for b in out["blockers"]] == [project, a]
    assert {r["id"]: r["blocker_ids"] for r in out["ready"]} == {"GOAL-002": [a], "GOAL-003": []}
    assert len(out["recent"]) == 20
    assert out["recent"][0] == {
        "id": out["recent"][0]["id"],
        "goal_id": "GOAL-002",
        "event_type": "fact",
        "message": "fact 29",
        "created_at": out["recent"][0]["created_at"],
    }


def test_brief_limits_hints_per_ready_goal_and_project(gg: GG) -> None:
    gg("goal", "add", "--kind", "root", "--title", "root")
    gg("goal", "add", "--title", "A")
    for i in range(7):
        gg("log", "add", "GOAL-002", "--type", "hint", "--message", f"goal hint {i}")
        gg("log", "add", "--type", "hint", "--message", f"project hint {i}")
    for i in range(25):
        gg("log", "add", "--type", "fact", "--message", f"fact {i}")

    out = gg("brief")

    assert [h["message"] for h in out["ready"][0]["hints"]] == [
        f"goal hint {i}" for i in range(6, 1, -1)
    ]
    assert [h["message"] for h in out["project_hints"]] == [
        f"project hint {i}" for i in range(6, 1, -1)
    ]


def test_brief_reports_all_minis_verified(gg: GG) -> None:
    gg("goal", "add", "--kind", "root", "--title", "root")
    gg("goal", "add", "--title", "A", "--acceptance", "動く")
    gg("goal", "verify", "GOAL-002", "--expect-version", "1", "--evidence", "動いた",
       "--commit", "abc")  # fmt: skip

    out = gg("brief")

    assert out["ready"] == []
    assert (out["root_verifiable"], out["empty_reason"]) == (True, "all_minis_verified")
