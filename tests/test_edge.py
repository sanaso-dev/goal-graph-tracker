from collections.abc import Callable

import pytest

from tests.conftest import GG, Result


@pytest.fixture
def graph(gg: GG) -> None:
    """Root GOAL-001 と mini GOAL-002〜004（いずれも Root が requires）。"""
    gg("goal", "add", "--kind", "root", "--title", "root")
    for title in ("A", "B", "C"):
        gg("goal", "add", "--title", title, "--acceptance", f"{title} が動く")


@pytest.mark.usefixtures("graph")
def test_requires_and_blocked_by_are_distinct(gg: GG) -> None:
    gg("edge", "add", "GOAL-002", "GOAL-003", "--relation", "requires")
    gg("edge", "add", "GOAL-002", "GOAL-004", "--relation", "blocked_by")

    view = gg("show", "GOAL-002")

    assert [g["id"] for g in view["requires"]] == ["GOAL-003"]
    assert [g["id"] for g in view["blocked_by"]] == ["GOAL-004"]
    assert [g["id"] for g in gg("show", "GOAL-004")["blocks"]] == ["GOAL-002"]


@pytest.mark.usefixtures("graph")
def test_adding_same_edge_twice_is_idempotent(gg: GG) -> None:
    first = gg("edge", "add", "GOAL-002", "GOAL-003", "--relation", "requires")
    second = gg("edge", "add", "GOAL-002", "GOAL-003", "--relation", "requires")

    assert (first["created"], second["created"]) == (True, False)


@pytest.mark.usefixtures("graph")
@pytest.mark.parametrize("relation", ["requires", "blocked_by"])
def test_self_reference_is_rejected(run: Callable[..., Result], relation: str) -> None:
    code, out = run("edge", "add", "GOAL-002", "GOAL-002", "--relation", relation)

    assert (code, out["error"]) == (1, "INVALID_EDGE")


@pytest.mark.usefixtures("graph")
def test_cycle_across_relations_is_rejected(gg: GG, run: Callable[..., Result]) -> None:
    gg("edge", "add", "GOAL-002", "GOAL-003", "--relation", "requires")
    gg("edge", "add", "GOAL-003", "GOAL-004", "--relation", "blocked_by")

    code, out = run("edge", "add", "GOAL-004", "GOAL-002", "--relation", "requires")

    assert (code, out["error"]) == (1, "CYCLE")
    assert out["existing_path"] == ["GOAL-002", "GOAL-003", "GOAL-004"]


@pytest.mark.usefixtures("graph")
def test_root_cannot_be_a_target(run: Callable[..., Result]) -> None:
    code, out = run("edge", "add", "GOAL-002", "GOAL-001", "--relation", "requires")

    assert (code, out["error"]) == (1, "INVALID_EDGE")


@pytest.mark.usefixtures("graph")
def test_blocked_by_source_must_be_mini(run: Callable[..., Result]) -> None:
    code, out = run("edge", "add", "GOAL-001", "GOAL-002", "--relation", "blocked_by")

    assert (code, out["error"]) == (1, "INVALID_EDGE")


@pytest.mark.usefixtures("graph")
def test_removing_last_requires_edge_is_rejected_as_orphan(run: Callable[..., Result]) -> None:
    code, out = run("edge", "remove", "GOAL-001", "GOAL-002", "--relation", "requires")

    assert (code, out["error"], out["orphan_goal_ids"]) == (1, "ORPHAN", ["GOAL-002"])


@pytest.mark.usefixtures("graph")
def test_requires_edge_can_be_moved_dynamically(gg: GG) -> None:
    gg("edge", "add", "GOAL-003", "GOAL-002", "--relation", "requires")

    out = gg(
        "edge",
        "remove",
        "GOAL-001",
        "GOAL-002",
        "--relation",
        "requires",
        "--reason",
        "A は B の一部と判明",
    )

    assert out["removed"] is True
    assert [g["id"] for g in gg("show", "GOAL-002")["required_by"]] == ["GOAL-003"]
    events = gg("log", "list", "GOAL-001", "--type", "relationship_changed")["events"]
    assert events[0]["payload"]["action"] == "removed"
    assert events[0]["payload"]["reason"] == "A は B の一部と判明"


@pytest.mark.usefixtures("graph")
def test_removing_missing_edge_is_reported(run: Callable[..., Result]) -> None:
    code, out = run("edge", "remove", "GOAL-002", "GOAL-003", "--relation", "requires")

    assert (code, out["error"]) == (1, "EDGE_NOT_FOUND")


@pytest.mark.usefixtures("graph")
def test_new_requires_from_verified_goal_invalidates_it(gg: GG) -> None:
    gg("goal", "verify", "GOAL-002", "--expect-version", "1", "--evidence", "x")

    out = gg("edge", "add", "GOAL-002", "GOAL-003", "--relation", "requires")

    assert out["invalidated"] == ["GOAL-002"]


def test_edges_cannot_cross_projects(gg: GG, run: Callable[..., Result]) -> None:
    from goalgraph import cli
    from tests.conftest import TEST_DATABASE_URL

    gg("goal", "add", "--kind", "root", "--title", "root")
    other = ["--project", "other-project-x", "--actor", "t"]
    cli.run(["goal", "add", "--kind", "root", "--title", "other", *other], TEST_DATABASE_URL)
    cli.run(["goal", "add", "--title", "other mini", *other], TEST_DATABASE_URL)

    code, out = run("edge", "add", "GOAL-001", "GOAL-002", "--relation", "requires")

    assert (code, out["error"]) == (1, "NOT_FOUND")
