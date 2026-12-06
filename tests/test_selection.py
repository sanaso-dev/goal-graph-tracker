"""Goal の選択（docs/contract.md の「Goal の選択」節）。"""

from collections.abc import Callable
from typing import Any

import pytest

from tests.conftest import GG, Result
from tests.fake_gh import REPO, FakeGH, issue_body


def _ready_ids(gg: GG) -> list[str]:
    return [g["id"] for g in gg("ready")["ready"]]


def _verify(gg: GG, goal_id: str) -> None:
    """acceptance_criteria が空なら設定してから verify する（空の Goal は verify できない）。"""
    goal = gg("goal", "show", goal_id)["goal"]
    version = goal["version"]
    if not goal["acceptance_criteria"]:
        gg("goal", "update", goal_id, "--expect-version", str(version), "--acceptance", "ok")
        version += 1
    gg("goal", "verify", goal_id, "--expect-version", str(version), "--evidence", "ok")


@pytest.fixture
def root(gg: GG) -> None:
    gg("goal", "add", "--kind", "root", "--title", "root")


# ---- ready ----


@pytest.mark.usefixtures("root")
def test_ready_lists_open_minis_without_unverified_dependencies(gg: GG) -> None:
    gg("goal", "add", "--title", "A")  # GOAL-002
    gg("goal", "add", "--title", "B")  # GOAL-003
    gg("goal", "add", "--title", "C", "--parent", "GOAL-002")  # GOAL-004
    gg("goal", "add", "--title", "D")  # GOAL-005
    gg("edge", "add", "GOAL-005", "GOAL-003", "--relation", "blocked_by")

    # A は子 C が未達、D は B を待つ
    assert _ready_ids(gg) == ["GOAL-003", "GOAL-004"]

    _verify(gg, "GOAL-003")
    _verify(gg, "GOAL-004")
    assert _ready_ids(gg) == ["GOAL-002", "GOAL-005"]


@pytest.mark.usefixtures("root")
def test_ready_excludes_verified_and_cancelled_goals(gg: GG) -> None:
    gg("goal", "add", "--title", "A")
    gg("goal", "add", "--title", "B")
    gg("goal", "add", "--title", "C")
    _verify(gg, "GOAL-002")
    gg("goal", "cancel", "GOAL-003", "--expect-version", "1", "--reason", "不要")

    out = gg("ready")

    assert [g["id"] for g in out["ready"]] == ["GOAL-004"]
    assert out["ready"][0]["title"] == "C"
    assert out["root"]["id"] == "GOAL-001"
    assert out["root_verifiable"] is False
    assert "empty_reason" not in out


def test_ready_without_root_is_root_missing(run: Callable[..., Result]) -> None:
    code, out = run("ready")

    assert code == 1
    assert out["error"] == "ROOT_MISSING"


@pytest.mark.usefixtures("root")
def test_ready_empty_while_root_unverified_reports_all_minis_verified(gg: GG) -> None:
    """GOAL.md §18.17「Root Goal 未達成、ready が空」: 終了ではなく再探索の材料を返す。"""
    gg("goal", "add", "--title", "A")
    _verify(gg, "GOAL-002")

    out = gg("ready")

    assert out["ready"] == []
    assert out["empty_reason"] == "all_minis_verified"
    assert out["root"]["status"] == "open"
    assert out["root_verifiable"] is True


@pytest.mark.usefixtures("root")
def test_ready_with_root_only_reports_all_minis_verified(gg: GG) -> None:
    out = gg("ready")

    assert out["ready"] == []
    assert out["empty_reason"] == "all_minis_verified"
    assert out["root_verifiable"] is True


@pytest.mark.usefixtures("root")
def test_ready_empty_after_root_verified(gg: GG) -> None:
    _verify(gg, "GOAL-001")

    out = gg("ready")

    assert out["ready"] == []
    assert out["empty_reason"] == "root_verified"
    assert out["root_verifiable"] is False


# ---- next ----


def _link(gg: GG, goal_id: str, number: int, relation: str) -> None:
    gg("issue", "link", goal_id, "--github", f"{REPO}#{number}", "--relation", relation)


def _no_label(number: int, **overrides: Any) -> dict[str, Any]:
    return issue_body(number, labels=[], **overrides)


@pytest.mark.usefixtures("root")
def test_next_orders_by_priority_then_high_priority_label_then_id(gg: GG, fake_gh: FakeGH) -> None:
    gg("goal", "add", "--title", "A")  # GOAL-002 P2
    gg("goal", "add", "--title", "B")  # GOAL-003 P2 + high-priority
    gg("goal", "add", "--title", "C", "--priority", "P1")  # GOAL-004
    gg("goal", "add", "--title", "D", "--priority", "P3")  # GOAL-005 P3 + high-priority
    fake_gh.respond(1, body=issue_body(1, labels=[{"name": "High-Priority"}]))
    fake_gh.respond(2)
    _link(gg, "GOAL-003", 1, "candidate")
    _link(gg, "GOAL-005", 2, "required")

    out = gg("next")

    assert [(c["goal_id"], c["reason"]) for c in out["candidates"]] == [
        ("GOAL-004", ["ready", "explicit_priority"]),
        ("GOAL-003", ["ready", "high_priority_label"]),
        ("GOAL-002", ["ready"]),
        ("GOAL-005", ["ready", "high_priority_label"]),
    ]
    labeled = out["candidates"][1]
    assert labeled["title"] == "B"
    assert labeled["priority"] == "P2"
    assert labeled["version"] == 1
    assert labeled["issues"][0]["issue"] == f"{REPO}#1"
    assert labeled["issues"][0]["github"]["labels"] == ["High-Priority"]
    assert out["ready_count"] == 4
    assert out["root"]["id"] == "GOAL-001"
    assert out["root_verifiable"] is False


@pytest.mark.usefixtures("root")
def test_next_ignores_deferred_and_closed_issues(gg: GG, fake_gh: FakeGH) -> None:
    gg("goal", "add", "--title", "A")  # GOAL-002
    gg("goal", "add", "--title", "B")  # GOAL-003
    fake_gh.respond(1)
    fake_gh.respond(2, body=issue_body(2, state="closed", state_reason="completed"))
    fake_gh.respond(3, body=_no_label(3))
    _link(gg, "GOAL-003", 1, "deferred")
    _link(gg, "GOAL-003", 2, "required")
    _link(gg, "GOAL-002", 3, "candidate")

    out = gg("next")

    assert [(c["goal_id"], c["reason"]) for c in out["candidates"]] == [
        ("GOAL-002", ["ready"]),
        ("GOAL-003", ["ready"]),
    ]
    assert [i["issue"] for i in out["candidates"][1]["issues"]] == [f"{REPO}#2"]


@pytest.mark.usefixtures("root")
def test_next_fetches_only_ready_goals_issues_once(gg: GG, fake_gh: FakeGH) -> None:
    gg("goal", "add", "--title", "A")  # GOAL-002
    gg("goal", "add", "--title", "B")  # GOAL-003
    gg("goal", "add", "--title", "C")  # GOAL-004 blocked
    gg("edge", "add", "GOAL-004", "GOAL-002", "--relation", "blocked_by")
    for n in (1, 2):
        fake_gh.respond(n, body=_no_label(n))
    _link(gg, "GOAL-002", 1, "candidate")
    _link(gg, "GOAL-003", 1, "required")
    _link(gg, "GOAL-004", 2, "required")
    calls_before = len(fake_gh.calls())

    gg("next")

    paths = [call[-1] for call in fake_gh.calls()[calls_before:]]
    assert paths == ["repos/org/repo/issues/1"]


@pytest.mark.usefixtures("root")
def test_next_tolerates_fetch_failure(gg: GG, fake_gh: FakeGH) -> None:
    gg("goal", "add", "--title", "A", "--priority", "P3")  # GOAL-002
    fake_gh.respond(1)
    _link(gg, "GOAL-002", 1, "required")
    fake_gh.respond(1, exit=1, stderr="gh: Server Error (HTTP 502)")

    out = gg("next")

    candidate = out["candidates"][0]
    assert candidate["reason"] == ["ready"]
    assert candidate["issues"][0]["github"] is None
    assert candidate["issues"][0]["github_error"]["error"] == "GITHUB_UNAVAILABLE"


@pytest.mark.usefixtures("root")
def test_next_no_fetch_does_not_call_gh(gg: GG, fake_gh: FakeGH) -> None:
    gg("goal", "add", "--title", "A")
    fake_gh.respond(1)
    _link(gg, "GOAL-002", 1, "required")
    calls_before = len(fake_gh.calls())

    out = gg("next", "--no-fetch")

    assert len(fake_gh.calls()) == calls_before
    candidate = out["candidates"][0]
    assert candidate["reason"] == ["ready"]
    assert candidate["issues"] == [
        {
            "goal_id": "GOAL-002",
            "issue": f"{REPO}#1",
            "repository": REPO,
            "number": 1,
            "relation": "required",
        }
    ]


@pytest.mark.usefixtures("root")
def test_next_lists_hints_without_using_them_for_order(gg: GG) -> None:
    gg("goal", "add", "--title", "A")  # GOAL-002
    gg("goal", "add", "--title", "B")  # GOAL-003
    for i in range(6):
        gg("log", "add", "GOAL-003", "--type", "hint", "--message", f"h{i}")
    gg("log", "add", "GOAL-002", "--type", "fact", "--message", "hint ではない")
    gg("log", "add", "--type", "hint", "--message", "Project 全体")

    out = gg("next", "--no-fetch")

    a, b = out["candidates"]
    assert (a["goal_id"], a["reason"], a["hints"]) == ("GOAL-002", ["ready"], [])
    assert b["reason"] == ["ready", "hint"]
    assert [h["message"] for h in b["hints"]] == ["h5", "h4", "h3", "h2", "h1"]
    assert set(b["hints"][0]) == {"id", "message", "actor", "created_at"}


@pytest.mark.usefixtures("root")
def test_next_limit(gg: GG) -> None:
    for title in ("A", "B", "C"):
        gg("goal", "add", "--title", title)

    out = gg("next", "--no-fetch", "--limit", "2")

    assert [c["goal_id"] for c in out["candidates"]] == ["GOAL-002", "GOAL-003"]
    assert out["ready_count"] == 3


@pytest.mark.usefixtures("root")
def test_next_empty_reports_reason(gg: GG) -> None:
    out = gg("next")

    assert out["candidates"] == []
    assert out["ready_count"] == 0
    assert out["empty_reason"] == "all_minis_verified"
    assert out["root_verifiable"] is True


@pytest.mark.usefixtures("root")
def test_next_keeps_goal_with_only_deferred_issues(gg: GG, fake_gh: FakeGH) -> None:
    gg("goal", "add", "--title", "A")
    fake_gh.respond(1)
    _link(gg, "GOAL-002", 1, "deferred")

    out = gg("next")

    assert [(c["goal_id"], c["issues"]) for c in out["candidates"]] == [("GOAL-002", [])]


def test_next_limit_must_be_positive(run: Callable[..., Result]) -> None:
    code, out = run("next", "--limit", "0")

    assert code == 2
    assert out["error"] == "USAGE"


# ---- Graph の変更と ready ----


@pytest.mark.usefixtures("root")
def test_cancelling_blocker_makes_source_ready(gg: GG) -> None:
    gg("goal", "add", "--title", "A")  # GOAL-002
    gg("goal", "add", "--title", "B")  # GOAL-003
    gg("edge", "add", "GOAL-002", "GOAL-003", "--relation", "blocked_by")
    assert _ready_ids(gg) == ["GOAL-003"]

    gg("goal", "cancel", "GOAL-003", "--expect-version", "1", "--reason", "不要")

    assert _ready_ids(gg) == ["GOAL-002"]


@pytest.mark.usefixtures("root")
def test_invalidated_child_is_ready_instead_of_parent(gg: GG) -> None:
    gg("goal", "add", "--title", "A")  # GOAL-002
    gg("goal", "add", "--title", "C", "--parent", "GOAL-002", "--acceptance", "c")  # GOAL-003
    _verify(gg, "GOAL-003")
    _verify(gg, "GOAL-002")
    assert gg("ready")["empty_reason"] == "all_minis_verified"

    gg("goal", "invalidate", "GOAL-003", "--expect-version", "2", "--reason", "壊れた")

    # 連鎖失効で親も open に戻るが、ready に現れるのは子だけ
    assert gg("goal", "show", "GOAL-002")["goal"]["status"] == "open"
    assert _ready_ids(gg) == ["GOAL-003"]
