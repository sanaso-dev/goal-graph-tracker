"""同時更新で不変条件が破れないこと（GOAL.md §18.16-5、§18.17）。"""

import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import psycopg

from goalgraph import service
from goalgraph.domain import Edge
from tests.conftest import GG, TEST_DATABASE_URL, Result


def _setup(gg: GG) -> None:
    gg("goal", "add", "--kind", "root", "--title", "root")
    gg("goal", "add", "--title", "A")
    gg("goal", "add", "--title", "B")


def test_concurrent_opposite_edges_never_form_cycle(
    gg: GG, run: Callable[..., Result], project: str
) -> None:
    """lock を持つ transaction の commit を待ってから検査し、逆向きの Edge は CYCLE になる。"""
    _setup(gg)
    holder = psycopg.connect(TEST_DATABASE_URL)
    ctx = service.Context(holder, project, "holder")
    service.add_edge(ctx, Edge("GOAL-002", "GOAL-003", "blocked_by"), None)  # 未 commit

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(run, "edge", "add", "GOAL-003", "GOAL-002", "--relation", "requires")
        threading.Event().wait(0.5)
        assert not future.done(), "lock を待たずに進んだ"
        holder.commit()
        holder.close()
        code, out = future.result(timeout=10)

    assert (code, out["error"]) == (1, "CYCLE")


def test_concurrent_cancel_and_edge_remove_never_orphan(
    gg: GG, run: Callable[..., Result], project: str
) -> None:
    """GOAL-004 の親は GOAL-002 と GOAL-003。片方の cancel と、もう片方の Edge 削除が競合する。"""
    _setup(gg)
    gg("goal", "add", "--title", "C", "--parent", "GOAL-002")
    gg("edge", "add", "GOAL-003", "GOAL-004", "--relation", "requires")
    holder = psycopg.connect(TEST_DATABASE_URL)
    ctx = service.Context(holder, project, "holder")
    service.cancel_goal(ctx, "GOAL-002", 1, "競合テスト")  # 未 commit

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(
            run, "edge", "remove", "GOAL-003", "GOAL-004", "--relation", "requires"
        )
        threading.Event().wait(0.5)
        holder.commit()
        holder.close()
        code, out = future.result(timeout=10)

    assert (code, out["error"]) == (1, "ORPHAN")
    assert [g["id"] for g in gg("show", "GOAL-004")["required_by"]] == ["GOAL-003"]


def test_two_agents_updating_same_goal_do_not_lose_updates(
    gg: GG, run: Callable[..., Result]
) -> None:
    _setup(gg)
    barrier = threading.Barrier(8)

    def update(i: int) -> Result:
        barrier.wait()
        return run("goal", "update", "GOAL-002", "--expect-version", "1", "--title", f"agent {i}")

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(update, range(8)))

    winners = [out for code, out in results if code == 0]
    losers = [out for code, out in results if code != 0]
    assert len(winners) == 1
    assert {out["error"] for out in losers} == {"VERSION_CONFLICT"}
    goal = gg("goal", "show", "GOAL-002")["goal"]
    assert (goal["title"], goal["version"]) == (winners[0]["goal"]["title"], 2)


def test_concurrent_random_edges_keep_graph_acyclic(gg: GG, run: Callable[..., Result]) -> None:
    gg("goal", "add", "--kind", "root", "--title", "root")
    for i in range(5):
        gg("goal", "add", "--title", f"M{i}")
    ids = [f"GOAL-{n:03d}" for n in range(2, 7)]
    pairs = [(a, b) for a in ids for b in ids if a != b]
    barrier = threading.Barrier(len(pairs))

    def add(pair: tuple[str, str]) -> Result:
        barrier.wait()
        return run("edge", "add", pair[0], pair[1], "--relation", "blocked_by")

    with ThreadPoolExecutor(max_workers=len(pairs)) as pool:
        results = list(pool.map(add, pairs))

    assert {out.get("error") for code, out in results if code != 0} <= {"CYCLE"}
    edges: list[dict[str, Any]] = gg("edge", "list")["edges"]
    blocked = {(e["source_id"], e["target_id"]) for e in edges if e["relation"] == "blocked_by"}
    # 全順序の推移閉包の中に逆向きの組が無い（= 非循環）ことを DFS で確かめる
    adjacency: dict[str, set[str]] = {}
    for s, t in blocked:
        adjacency.setdefault(s, set()).add(t)

    def reachable(start: str) -> set[str]:
        seen, stack = set(), [start]
        while stack:
            for nxt in adjacency.get(stack.pop(), set()):
                if nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        return seen

    assert all(node not in reachable(node) for node in ids)


def test_concurrent_resolutions_of_same_blocker_record_only_one(
    gg: GG, run: Callable[..., Result], project: str
) -> None:
    """解消の検査は lock の下で行い、先行する解消の commit を読んでから拒否する。"""
    data = '{"blocker": {"kind": "human_decision"}}'
    blocker = gg("log", "add", "--type", "fact", "--message", "m", "--data", data)["event"]["id"]
    resolution = {"blocker_resolved": blocker}
    holder = psycopg.connect(TEST_DATABASE_URL)
    ctx = service.Context(holder, project, "holder")
    service.add_log(ctx, None, "decision", "先に解消", resolution)  # 未 commit

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(
            run, "log", "add", "--type", "decision", "--message", "後から解消",
            "--data", f'{{"blocker_resolved": {blocker}}}',
        )  # fmt: skip
        threading.Event().wait(0.5)
        assert not future.done(), "lock を待たずに進んだ"
        holder.commit()
        holder.close()
        code, out = future.result(timeout=10)

    assert (code, out["error"]) == (2, "USAGE")
