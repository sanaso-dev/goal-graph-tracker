"""CLI の各 command に対応する use case。意味論は docs/contract.md。

各関数は呼び出し側が開いた transaction の中で動き、commit しない。
変更系は最初に Project lock を取り、検査と書き込みを同じ transaction で行う。
"""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Any

from goalgraph import domain, github, store
from goalgraph.domain import Edge, Goal, IssueLink, IssueRef
from goalgraph.errors import GGError
from goalgraph.store import Conn

Json = dict[str, Any]


@dataclass(frozen=True)
class Context:
    conn: Conn
    project_id: str
    actor: str
    # Project の github_owners（.goalgraph.toml）。None なら owner では絞らない
    github_owners: frozenset[str] | None = None


@dataclass
class _Graph:
    """lock 取得後に読み込んだ Project 全体。変更に合わせてメモリ上でも更新する。"""

    goals: dict[str, Goal]
    edges: list[Edge]

    def goal(self, goal_id: str) -> Goal:
        if goal_id not in self.goals:
            raise GGError("NOT_FOUND", f"Goal が存在しない: {goal_id}", goal_id=goal_id)
        return self.goals[goal_id]

    def root(self) -> Goal | None:
        return next((g for g in self.goals.values() if g.kind == "root"), None)


def _locked_graph(ctx: Context) -> _Graph:
    store.lock_project(ctx.conn, ctx.project_id)
    return _Graph(
        goals=store.load_goals(ctx.conn, ctx.project_id),
        edges=store.load_edges(ctx.conn, ctx.project_id),
    )


def _event(ctx: Context, goal_id: str | None, event_type: str, payload: Mapping[str, Any]) -> Json:
    return store.insert_event(ctx.conn, ctx.project_id, goal_id, ctx.actor, event_type, payload)


def _check_version(ctx: Context, goal: Goal, expected: int, proposed: Mapping[str, Any]) -> None:
    if goal.version == expected:
        return
    current = goal.to_json()
    history = store.version_history(ctx.conn, ctx.project_id, goal.id)
    base, reason = domain.reconstruct_base(current, history, expected)
    details: Json = {
        "expected_version": expected,
        "actual_version": goal.version,
        "current": current,
        "proposed": dict(proposed),
        "base": base,
    }
    if reason is not None:
        details["base_unavailable_reason"] = reason
    raise GGError("VERSION_CONFLICT", f"{goal.id} の version が一致しない", **details)


def _apply_change(
    ctx: Context,
    graph: _Graph,
    goal: Goal,
    fields: Mapping[str, Any],
    event_type: str,
    extra_payload: Mapping[str, Any],
) -> Goal:
    """Goal 行を更新し、変更内容を Timeline に記録する。version は検査済みの前提。"""
    updated = store.update_goal(ctx.conn, ctx.project_id, goal.id, goal.version, fields)
    if updated is None:  # lock 下では起きない。起きたら整合性の破れとして扱う
        raise GGError("VERSION_CONFLICT", f"{goal.id} が並行して変更された", goal_id=goal.id)
    changes = domain.changes_between(
        {k: getattr(goal, k) for k in fields}, {k: getattr(updated, k) for k in fields}
    )
    _event(
        ctx,
        goal.id,
        event_type,
        {
            "from_version": goal.version,
            "to_version": updated.version,
            "changes": changes,
            **extra_payload,
        },
    )
    graph.goals[goal.id] = updated
    return updated


def _invalidate_ancestors(ctx: Context, graph: _Graph, cause_ids: Iterable[str]) -> list[str]:
    """verified の不変条件を回復する連鎖失効。cause_ids の verified な祖先を open に戻す。"""
    cause_ids = list(cause_ids)
    ancestors = domain.verified_ancestors(cause_ids, graph.goals, graph.edges)
    cause = cause_ids[0] if len(cause_ids) == 1 else cause_ids
    for goal_id in ancestors:
        _apply_change(
            ctx,
            graph,
            graph.goals[goal_id],
            {"status": "open"},
            "invalidated",
            {"reason": "必要条件の Goal が verified でなくなった", "cause_goal_id": cause},
        )
    return ancestors


def _add_edge(ctx: Context, graph: _Graph, edge: Edge, reason: str | None) -> bool:
    source, target = graph.goal(edge.source_id), graph.goal(edge.target_id)
    domain.validate_edge(source, target, edge.relation)
    if edge in graph.edges:
        return False
    path = domain.find_path(graph.edges, edge.target_id, edge.source_id)
    if path is not None:
        raise GGError(
            "CYCLE",
            f"{edge.source_id} -> {edge.target_id} は循環する",
            edge=edge.to_json(),
            existing_path=path,
        )
    store.insert_edge(ctx.conn, ctx.project_id, edge)
    graph.edges.append(edge)
    _event(
        ctx,
        edge.source_id,
        "relationship_changed",
        {"action": "added", **edge.to_json(), "reason": reason},
    )
    return True


def _remove_edges(ctx: Context, graph: _Graph, edges: list[Edge], reason: str | None) -> None:
    for edge in edges:
        store.delete_edge(ctx.conn, ctx.project_id, edge)
        graph.edges.remove(edge)
        _event(
            ctx,
            edge.source_id,
            "relationship_changed",
            {"action": "removed", **edge.to_json(), "reason": reason},
        )


def _require_invalidation_if_new_requirement(
    ctx: Context, graph: _Graph, parent_id: str, child_id: str
) -> list[str]:
    """parent が verified な状態で verified でない child を requires したら連鎖失効する。"""
    parent, child = graph.goals[parent_id], graph.goals[child_id]
    if parent.status != "verified" or child.status == "verified":
        return []
    return _invalidate_ancestors(ctx, graph, [child_id])


def _ensure_no_orphan(graph: _Graph, goals: Mapping[str, Goal], edges: list[Edge]) -> None:
    orphans = domain.unreachable_minis(goals, edges)
    if orphans:
        raise GGError(
            "ORPHAN", "Root から requires で到達できない Goal ができる", orphan_goal_ids=orphans
        )


# ---- Goal ----


def add_goal(
    ctx: Context,
    *,
    kind: str,
    title: str,
    description: str,
    acceptance_criteria: str,
    priority: str,
    parent_id: str | None,
) -> Json:
    graph = _locked_graph(ctx)
    root = graph.root()
    if kind == "root":
        if root is not None:
            raise GGError("ROOT_EXISTS", "Root Goal は既に存在する", root_id=root.id)
        if parent_id is not None:
            raise GGError("USAGE", "Root Goal に --parent は指定できない")
    elif root is None:
        raise GGError("ROOT_MISSING", "mini Goal の前に Root Goal を作る")
    parent = None
    if kind == "mini":
        parent = graph.goal(parent_id) if parent_id else root
        assert parent is not None
        if parent.status == "cancelled":
            raise GGError("INVALID_EDGE", "cancelled な Goal を親にできない", goal_id=parent.id)

    fields = {
        "kind": kind,
        "title": title,
        "description": description,
        "acceptance_criteria": acceptance_criteria,
        "priority": priority,
    }
    goal = store.insert_goal(ctx.conn, ctx.project_id, domain.next_goal_id(graph.goals), fields)
    graph.goals[goal.id] = goal
    snapshot = goal.to_json()
    for key in ("project_id", "created_at", "updated_at"):
        snapshot.pop(key)
    _event(ctx, goal.id, "created", {"version": goal.version, "snapshot": snapshot})

    invalidated: list[str] = []
    if parent is not None:
        _add_edge(ctx, graph, Edge(parent.id, goal.id, "requires"), "mini Goal の作成")
        invalidated = _require_invalidation_if_new_requirement(ctx, graph, parent.id, goal.id)
    return {"goal": goal.to_json(), "invalidated": invalidated}


def show_goal(ctx: Context, goal_id: str | None, root: bool) -> Json:
    if root:
        goal = store.get_root(ctx.conn, ctx.project_id)
        if goal is None:
            raise GGError("ROOT_MISSING", "Root Goal が無い")
    else:
        assert goal_id is not None
        goal = store.get_goal(ctx.conn, ctx.project_id, goal_id)
    return {"goal": goal.to_json()}


def list_goals(ctx: Context, status: str | None, kind: str | None) -> Json:
    goals = store.load_goals(ctx.conn, ctx.project_id).values()
    return {
        "goals": [
            g.to_json()
            for g in goals
            if (status is None or g.status == status) and (kind is None or g.kind == kind)
        ]
    }


# verified な Goal で変更できない field。Goal の意味を変えうるので、旧い意味での検証結果を残さない
_VERIFIED_FROZEN_FIELDS = frozenset({"title", "description", "acceptance_criteria"})


def update_goal(
    ctx: Context, goal_id: str, expected_version: int, fields: Mapping[str, Any], reason: str | None
) -> Json:
    graph = _locked_graph(ctx)
    goal = graph.goal(goal_id)
    _check_version(ctx, goal, expected_version, fields)
    if goal.status == "cancelled":
        raise GGError(
            "INVALID_TRANSITION", "cancelled な Goal は update できない", status=goal.status
        )
    changed = {k: v for k, v in fields.items() if getattr(goal, k) != v}
    frozen = sorted(_VERIFIED_FROZEN_FIELDS & changed.keys())
    if goal.status == "verified" and frozen:
        raise GGError(
            "INVALID_TRANSITION",
            f"verified な Goal の {', '.join(frozen)} は invalidate してから変更する",
            status=goal.status,
            fields=frozen,
        )
    if not changed:
        return {"goal": goal.to_json(), "changed": False}
    updated = _apply_change(ctx, graph, goal, changed, "updated", {"reason": reason})
    return {"goal": updated.to_json(), "changed": True}


def verify_goal(
    ctx: Context,
    goal_id: str,
    expected_version: int,
    *,
    evidence: str,
    method: str | None,
    repository: str | None,
    commit: str | None,
    worktree_dirty: bool | None,
) -> Json:
    graph = _locked_graph(ctx)
    goal = graph.goal(goal_id)
    proposed = {"status": "verified", "evidence": evidence}
    _check_version(ctx, goal, expected_version, proposed)
    if goal.status != "open":
        raise GGError(
            "INVALID_TRANSITION", f"{goal.status} の Goal は verify できない", status=goal.status
        )
    if not goal.acceptance_criteria.strip():
        raise GGError(
            "INVALID_TRANSITION",
            "acceptance_criteria が空の Goal は verify できない。先に goal update で設定する",
            status=goal.status,
        )
    unmet = domain.unmet_requirements(goal.id, graph.goals, graph.edges)
    if unmet:
        raise GGError(
            "UNMET_REQUIREMENTS",
            "requires している Goal が verified でない",
            unmet_goal_ids=unmet,
        )
    updated = _apply_change(
        ctx,
        graph,
        goal,
        {"status": "verified"},
        "verified",
        {
            "evidence": evidence,
            "method": method,
            "acceptance_criteria": goal.acceptance_criteria,
            "repository": repository,
            "commit": commit,
            "worktree_dirty": worktree_dirty,
        },
    )
    required = [
        str(link.issue)
        for link in store.load_links(ctx.conn, ctx.project_id, goal.id)
        if link.relation == "required"
    ]
    return {"goal": updated.to_json(), "invalidated": [], "required_issues": required}


def invalidate_goal(ctx: Context, goal_id: str, expected_version: int, reason: str) -> Json:
    graph = _locked_graph(ctx)
    goal = graph.goal(goal_id)
    _check_version(ctx, goal, expected_version, {"status": "open", "reason": reason})
    if goal.status != "verified":
        raise GGError(
            "INVALID_TRANSITION",
            f"{goal.status} の Goal は invalidate できない",
            status=goal.status,
        )
    updated = _apply_change(
        ctx,
        graph,
        goal,
        {"status": "open"},
        "invalidated",
        {"reason": reason, "cause_goal_id": None},
    )
    invalidated = _invalidate_ancestors(ctx, graph, [goal.id])
    return {"goal": updated.to_json(), "invalidated": invalidated}


def cancel_goal(ctx: Context, goal_id: str, expected_version: int, reason: str) -> Json:
    graph = _locked_graph(ctx)
    goal = graph.goal(goal_id)
    _check_version(ctx, goal, expected_version, {"status": "cancelled", "reason": reason})
    if goal.kind != "mini" or goal.status == "cancelled":
        raise GGError(
            "INVALID_TRANSITION",
            "cancel できるのは cancelled でない mini Goal だけ",
            kind=goal.kind,
            status=goal.status,
        )
    touching = [e for e in graph.edges if goal.id in (e.source_id, e.target_id)]
    remaining = [e for e in graph.edges if e not in touching]
    _ensure_no_orphan(graph, {**graph.goals, goal.id: replace(goal, status="cancelled")}, remaining)
    _remove_edges(ctx, graph, touching, f"{goal.id} の cancel: {reason}")
    updated = _apply_change(
        ctx, graph, goal, {"status": "cancelled"}, "updated", {"reason": reason}
    )
    return {"goal": updated.to_json(), "removed_edges": [e.to_json() for e in touching]}


def reopen_goal(
    ctx: Context, goal_id: str, expected_version: int, reason: str, parent_id: str | None
) -> Json:
    graph = _locked_graph(ctx)
    goal = graph.goal(goal_id)
    _check_version(ctx, goal, expected_version, {"status": "open", "reason": reason})
    if goal.status != "cancelled":
        raise GGError(
            "INVALID_TRANSITION", f"{goal.status} の Goal は reopen できない", status=goal.status
        )
    root = graph.root()
    parent = graph.goal(parent_id) if parent_id else root
    if parent is None:
        raise GGError("ROOT_MISSING", "Root Goal が無い")
    updated = _apply_change(ctx, graph, goal, {"status": "open"}, "updated", {"reason": reason})
    _add_edge(ctx, graph, Edge(parent.id, goal.id, "requires"), f"{goal.id} の reopen: {reason}")
    invalidated = _require_invalidation_if_new_requirement(ctx, graph, parent.id, goal.id)
    return {
        "goal": graph.goals[goal.id].to_json() if invalidated else updated.to_json(),
        "invalidated": invalidated,
    }


# ---- Edge ----


def add_edge(ctx: Context, edge: Edge, reason: str | None) -> Json:
    graph = _locked_graph(ctx)
    created = _add_edge(ctx, graph, edge, reason)
    invalidated: list[str] = []
    if created and edge.relation == "requires":
        invalidated = _require_invalidation_if_new_requirement(
            ctx, graph, edge.source_id, edge.target_id
        )
    return {"edge": edge.to_json(), "created": created, "invalidated": invalidated}


def remove_edge(ctx: Context, edge: Edge, reason: str | None) -> Json:
    graph = _locked_graph(ctx)
    graph.goal(edge.source_id)
    graph.goal(edge.target_id)
    if edge not in graph.edges:
        raise GGError("EDGE_NOT_FOUND", "Edge が存在しない", edge=edge.to_json())
    remaining = [e for e in graph.edges if e != edge]
    _ensure_no_orphan(graph, graph.goals, remaining)
    _remove_edges(ctx, graph, [edge], reason)
    return {"edge": edge.to_json(), "removed": True}


def list_edges(ctx: Context, goal_id: str | None) -> Json:
    edges = store.load_edges(ctx.conn, ctx.project_id)
    if goal_id is not None:
        store.get_goal(ctx.conn, ctx.project_id, goal_id)
        edges = [e for e in edges if goal_id in (e.source_id, e.target_id)]
    return {"edges": [e.to_json() for e in edges]}


# ---- Issue ----


def _issue_event(
    ctx: Context,
    link: IssueLink,
    action: str,
    from_relation: str | None,
    to_relation: str | None,
    reason: str | None,
) -> None:
    _event(
        ctx,
        link.goal_id,
        "issue_linked",
        {
            "action": action,
            "issue": str(link.issue),
            "from_relation": from_relation,
            "to_relation": to_relation,
            "reason": reason,
        },
    )


def _check_new_link(goal: Goal) -> None:
    if goal.status == "cancelled":
        raise GGError(
            "INVALID_TRANSITION",
            "cancelled な Goal に Issue を関連付けられない",
            status=goal.status,
        )


def link_issue(
    ctx: Context, goal_id: str, issue: IssueRef, relation: str, reason: str | None
) -> Json:
    # gh の応答待ちで Project の変更を止めないよう、gh は lock の前に呼ぶ（READ COMMITTED なので
    # lock 後の読み直しは最新の commit を見る）
    fetched = False
    if store.get_link(ctx.conn, ctx.project_id, goal_id, issue) is None:
        _check_new_link(store.get_goal(ctx.conn, ctx.project_id, goal_id))
        github.fetch_issue(
            issue, ctx.github_owners
        )  # 存在して Issue であることの確認。失敗したら書き込まない
        fetched = True

    graph = _locked_graph(ctx)
    goal = graph.goal(goal_id)
    link = IssueLink(goal.id, issue, relation)
    existing = store.get_link(ctx.conn, ctx.project_id, goal.id, issue)
    if existing is not None and existing.relation == relation:
        return {"link": link.to_json(), "changed": False}
    if existing is None:
        _check_new_link(goal)
        if not fetched:  # 読み直すまでの間に unlink された。まれなので lock を持ったまま確かめる
            github.fetch_issue(issue, ctx.github_owners)
    elif reason is None:
        raise GGError("USAGE", "relation の変更には --reason が必要", relation=existing.relation)
    store.upsert_link(ctx.conn, ctx.project_id, link)
    if existing is None:
        _issue_event(ctx, link, "linked", None, relation, reason)
    else:
        _issue_event(ctx, link, "relation_changed", existing.relation, relation, reason)
    return {"link": link.to_json(), "changed": True}


def unlink_issue(ctx: Context, goal_id: str, issue: IssueRef, reason: str | None) -> Json:
    graph = _locked_graph(ctx)
    goal = graph.goal(goal_id)
    existing = store.get_link(ctx.conn, ctx.project_id, goal.id, issue)
    if existing is None:
        raise GGError(
            "LINK_NOT_FOUND", "Issue の関連付けが存在しない", goal_id=goal.id, issue=str(issue)
        )
    store.delete_link(ctx.conn, ctx.project_id, existing)
    _issue_event(ctx, existing, "unlinked", existing.relation, None, reason)
    return {"link": existing.to_json(), "removed": True}


def list_issues(ctx: Context, goal_id: str | None) -> Json:
    if goal_id is not None:
        store.get_goal(ctx.conn, ctx.project_id, goal_id)
    return {
        "links": [link.to_json() for link in store.load_links(ctx.conn, ctx.project_id, goal_id)]
    }


# この host では以降も失敗すると見なせる取得エラー。403 は repo 単位でも起きるので含めない
_HOST_WIDE_ERRORS = frozenset({"GITHUB_UNAVAILABLE"})


def attach_github(links: list[Json], owners: frozenset[str] | None = None) -> None:
    """list_issues の各関連付けに GitHub の情報を足す。DB の transaction の外で呼ぶ。

    同じ Issue は 1 回だけ取得し、一時的に取得できない host の残りは gh を呼ばない。
    1 件の取得失敗で一覧全体を失敗させない。
    """
    results: dict[str, Json | GGError] = {}
    failed_hosts: dict[str, GGError] = {}
    for item in links:
        host, owner, repo = item["repository"].split("/")
        ref = IssueRef(host, owner, repo, item["number"])
        key = str(ref)
        if key not in results:
            if host in failed_hosts:
                results[key] = failed_hosts[host]
            else:
                try:
                    results[key] = github.fetch_issue(ref, owners)
                except GGError as e:
                    results[key] = e
                    if e.code in _HOST_WIDE_ERRORS:
                        failed_hosts[host] = e
        result = results[key]
        if isinstance(result, GGError):
            item["github"] = None
            item["github_error"] = {"error": result.code, "message": result.message}
        else:
            item["github"] = result


# ---- Current View ----


def show(ctx: Context, goal_id: str | None) -> Json:
    goals = store.load_goals(ctx.conn, ctx.project_id)
    edges = store.load_edges(ctx.conn, ctx.project_id)
    if goal_id is None:
        root = next((g for g in goals.values() if g.kind == "root"), None)
        return {
            "project_id": ctx.project_id,
            "root": None if root is None else root.to_json(),
            "goals": [g.to_json() for g in goals.values()],
            "edges": [e.to_json() for e in edges],
        }
    if goal_id not in goals:
        raise GGError("NOT_FOUND", f"Goal が存在しない: {goal_id}", goal_id=goal_id)

    def neighbors(pick: Callable[[Edge], str | None]) -> list[Json]:
        ids = sorted({i for e in edges if (i := pick(e)) is not None})
        return [{"id": i, "title": goals[i].title, "status": goals[i].status} for i in ids]

    def outgoing(relation: str) -> Callable[[Edge], str | None]:
        return lambda e: e.target_id if e.source_id == goal_id and e.relation == relation else None

    def incoming(relation: str) -> Callable[[Edge], str | None]:
        return lambda e: e.source_id if e.target_id == goal_id and e.relation == relation else None

    return {
        "goal": goals[goal_id].to_json(),
        "requires": neighbors(outgoing("requires")),
        "required_by": neighbors(incoming("requires")),
        "blocked_by": neighbors(outgoing("blocked_by")),
        "blocks": neighbors(incoming("blocked_by")),
    }


# ---- Goal の選択 ----


def ready(ctx: Context) -> Json:
    goals = store.load_goals(ctx.conn, ctx.project_id)
    edges = store.load_edges(ctx.conn, ctx.project_id)
    root = next((g for g in goals.values() if g.kind == "root"), None)
    if root is None:
        raise GGError("ROOT_MISSING", "Root Goal が無い")
    ready_goals = domain.ready_goals(goals, edges)
    result: Json = {
        "root": root.to_json(),
        "root_verifiable": root.status == "open"
        and not domain.unmet_requirements(root.id, goals, edges),
        "ready": [g.to_json() for g in ready_goals],
    }
    if not ready_goals:
        # open な mini があれば ready は空にならない（contract.md）。空なら mini はすべて達成済み
        result["empty_reason"] = (
            "root_verified" if root.status == "verified" else "all_minis_verified"
        )
    return result


# next が列挙する Goal ごとの hint の件数
_HINT_LIMIT = 5
# next が並べ替えと出力に使う Issue の relation
# deferred は優先度が高くても候補にしない（GOAL.md §6.2）
_ACTIVE_ISSUE_RELATIONS = ("required", "candidate")


def next_candidates(ctx: Context) -> Json:
    """ready な Goal に関連 Issue と hint を付けて返す。並べ替えは rank_next（gh の取得後）。"""
    result = ready(ctx)
    ready_goals = result.pop("ready")
    issues: dict[str, list[Json]] = {}
    for link in store.load_links(ctx.conn, ctx.project_id):
        if link.relation in _ACTIVE_ISSUE_RELATIONS:
            issues.setdefault(link.goal_id, []).append(link.to_json())
    hints = store.recent_events_by_goal(
        ctx.conn, ctx.project_id, [g["id"] for g in ready_goals], "hint", _HINT_LIMIT
    )
    result["ready_count"] = len(ready_goals)
    result["candidates"] = [
        {
            "goal_id": g["id"],
            "title": g["title"],
            "priority": g["priority"],
            "version": g["version"],
            "issues": issues.get(g["id"], []),
            "hints": [
                {
                    "id": event["id"],
                    "message": event["payload"].get("message"),
                    "actor": event["actor"],
                    "created_at": event["created_at"],
                }
                for event in hints.get(g["id"], [])
            ],
        }
        for g in ready_goals
    ]
    return result


def rank_next(
    result: Json, *, fetch: bool, limit: int, owners: frozenset[str] | None = None
) -> None:
    """next_candidates の結果を並べ替えて limit 件に絞る。DB の transaction の外で呼ぶ。

    fetch なら ready 全件の関連 Issue を gh で取得してから並べる（label が順序を変えるため）。
    """
    candidates: list[Json] = result["candidates"]
    if fetch:
        attach_github([issue for c in candidates for issue in c["issues"]], owners)
    result["candidates"] = domain.rank_candidates(candidates)[:limit]


# ---- Timeline ----


def add_log(
    ctx: Context, goal_id: str | None, log_type: str, message: str, data: Mapping[str, Any] | None
) -> Json:
    if goal_id is not None:
        store.get_goal(ctx.conn, ctx.project_id, goal_id)
    payload: Json = {"message": message}
    if data is not None:
        if "blocker_resolved" in data:
            _check_blocker_resolution(ctx, data["blocker_resolved"])
        payload["data"] = dict(data)
    return {"event": _event(ctx, goal_id, log_type, payload)}


def _check_blocker_resolution(ctx: Context, ref: object) -> None:
    """解消の参照先が、同じ Project の未解決の Blocker であること。

    同じ Blocker の解消が並行しても 1 つだけ通るよう、lock の下で検査する。
    """
    if not isinstance(ref, int) or isinstance(ref, bool):
        raise GGError("USAGE", "blocker_resolved は Event の id（整数）")
    store.lock_project(ctx.conn, ctx.project_id)
    unresolved = domain.unresolved_blockers(store.blocker_events(ctx.conn, ctx.project_id))
    if any(event["id"] == ref for event in unresolved):
        return
    if not store.event_exists(ctx.conn, ctx.project_id, ref):
        raise GGError("NOT_FOUND", f"Event が存在しない: {ref}", event_id=ref)
    raise GGError("USAGE", f"Event {ref} は未解決の Blocker でない", event_id=ref)


def list_blockers(ctx: Context, goal_id: str | None) -> Json:
    """ID を指定すると、その Goal と Project 全体（goal_id が null）の Blocker を返す。"""
    if goal_id is not None:
        store.get_goal(ctx.conn, ctx.project_id, goal_id)
    blockers = domain.unresolved_blockers(store.blocker_events(ctx.conn, ctx.project_id))
    return {"blockers": [b for b in blockers if goal_id is None or b["goal_id"] in (goal_id, None)]}


# brief の recent の件数
_BRIEF_RECENT_LIMIT = 20
# brief の Goal の軽量形式に含める field
_BRIEF_GOAL_FIELDS = ("id", "kind", "title", "status", "priority", "version")


def _brief_event(event: Mapping[str, Any]) -> Json:
    """Event の軽量形式。data は含めない。"""
    return {
        "id": event["id"],
        "goal_id": event["goal_id"],
        "event_type": event["event_type"],
        "message": event["payload"].get("message"),
        "created_at": event["created_at"],
    }


def brief(ctx: Context) -> Json:
    """Root モードの状態の復元に必要な情報を 1 つの snapshot から集める。判断はしない。"""
    goals = store.load_goals(ctx.conn, ctx.project_id)
    edges = store.load_edges(ctx.conn, ctx.project_id)
    root = next((g for g in goals.values() if g.kind == "root"), None)
    blockers = domain.unresolved_blockers(store.blocker_events(ctx.conn, ctx.project_id))
    ready_goals = domain.ready_goals(goals, edges) if root is not None else []
    hints = store.recent_events_by_goal(
        ctx.conn, ctx.project_id, [g.id for g in ready_goals], "hint", _HINT_LIMIT
    )
    result: Json = {
        "project_id": ctx.project_id,
        "root": None if root is None else root.to_json(),
        "goals": [{k: getattr(g, k) for k in _BRIEF_GOAL_FIELDS} for g in goals.values()],
        "edges": [e.to_json() for e in edges],
        "progress": {
            status: sum(1 for g in goals.values() if g.kind == "mini" and g.status == status)
            for status in domain.STATUSES
        },
        "root_verifiable": root is not None
        and root.status == "open"
        and not domain.unmet_requirements(root.id, goals, edges),
        "ready": [
            {
                **{k: getattr(g, k) for k in _BRIEF_GOAL_FIELDS},
                "blocker_ids": [b["id"] for b in blockers if b["goal_id"] == g.id],
                "hints": [_brief_event(h) for h in hints.get(g.id, [])],
            }
            for g in ready_goals
        ],
        "blockers": blockers,
        "recent": [
            _brief_event(e)
            for e in store.list_events(ctx.conn, ctx.project_id, None, None, _BRIEF_RECENT_LIMIT)
        ],
        "project_hints": [
            _brief_event(e)
            for e in store.project_level_events(ctx.conn, ctx.project_id, "hint", _HINT_LIMIT)
        ],
    }
    if root is not None and not ready_goals:
        result["empty_reason"] = (
            "root_verified" if root.status == "verified" else "all_minis_verified"
        )
    return result


def list_logs(ctx: Context, goal_id: str | None, event_type: str | None, limit: int) -> Json:
    if goal_id is not None:
        store.get_goal(ctx.conn, ctx.project_id, goal_id)
    return {"events": store.list_events(ctx.conn, ctx.project_id, goal_id, event_type, limit)}
