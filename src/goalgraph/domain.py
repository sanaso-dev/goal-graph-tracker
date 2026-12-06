"""Goal Graph の純粋なロジック。DB や外部プロセスに触れない。意味論は docs/contract.md。"""

import re
from collections import deque
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from goalgraph.errors import GGError

PROJECT_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
GOAL_ID_PATTERN = re.compile(r"^GOAL-([0-9]{3,})$")
KINDS = ("root", "mini")
STATUSES = ("open", "verified", "cancelled")
PRIORITIES = ("P0", "P1", "P2", "P3")
RELATIONS = ("requires", "blocked_by")
LOG_TYPES = ("fact", "hint", "decision", "result")
ISSUE_RELATIONS = ("required", "candidate", "deferred")
# goal_issues.issue_number は PostgreSQL の integer
MAX_ISSUE_NUMBER = 2**31 - 1
# goal update で変更できる field
EDITABLE_FIELDS = ("title", "description", "acceptance_criteria", "priority")


@dataclass(frozen=True)
class Goal:
    project_id: str
    id: str
    kind: str
    title: str
    description: str
    acceptance_criteria: str
    status: str
    priority: str
    version: int
    created_at: datetime
    updated_at: datetime

    def to_json(self) -> dict[str, Any]:
        data = asdict(self)
        data["created_at"] = self.created_at.isoformat()
        data["updated_at"] = self.updated_at.isoformat()
        return data


@dataclass(frozen=True)
class Edge:
    source_id: str
    target_id: str
    relation: str

    def to_json(self) -> dict[str, str]:
        return asdict(self)


@dataclass(frozen=True)
class IssueRef:
    """GitHub Issue の識別子。正規形は `<host>/<owner>/<repo>#<number>`（すべて小文字）。"""

    host: str
    owner: str
    repo: str
    number: int

    @property
    def repository(self) -> str:
        return f"{self.host}/{self.owner}/{self.repo}"

    def __str__(self) -> str:
        return f"{self.repository}#{self.number}"


@dataclass(frozen=True)
class IssueLink:
    goal_id: str
    issue: IssueRef
    relation: str

    def to_json(self) -> dict[str, Any]:
        return {
            "goal_id": self.goal_id,
            "issue": str(self.issue),
            "repository": self.issue.repository,
            "number": self.issue.number,
            "relation": self.relation,
        }


# `.` だけの名前は gh api の path を別の endpoint に変えるので受け付けない
_NAME = r"(?!\.+(?:[/#]|$))[A-Za-z0-9._-]+"
_ISSUE_REF_PATTERNS = (
    re.compile(
        rf"^(?P<host>{_NAME})/(?P<owner>{_NAME})/(?P<repo>{_NAME})#(?P<number>[0-9]{{1,10}})$"
    ),
    re.compile(rf"^(?P<owner>{_NAME})/(?P<repo>{_NAME})#(?P<number>[0-9]{{1,10}})$"),
    re.compile(
        rf"^https?://(?P<host>{_NAME})/(?P<owner>{_NAME})/(?P<repo>{_NAME})/issues/"
        r"(?P<number>[0-9]{1,10})/?(?:[?#].*)?$"
    ),
)


def parse_issue_ref(text: str, default_host: str | None) -> IssueRef:
    """`--github` の値を正規化する。host を省略した形は default_host が無ければ受け付けない。"""
    for pattern in _ISSUE_REF_PATTERNS:
        if m := pattern.fullmatch(text):
            if "host" not in m.groupdict():
                # host を補った形も同じ規則で検査する（default_host は環境変数由来で未検証）
                m = _ISSUE_REF_PATTERNS[0].fullmatch(f"{default_host}/{text}")
                if default_host is None or m is None:
                    break
            number = int(m["number"])
            if not 1 <= number <= MAX_ISSUE_NUMBER:
                break
            return IssueRef(m["host"].lower(), m["owner"].lower(), m["repo"].lower(), number)
    raise GGError(
        "USAGE",
        f"Issue の参照として読めない: {text!r}",
        accepted=[
            "<host>/<owner>/<repo>#<number>",
            "Issue URL",
            "<owner>/<repo>#<number>（GH_HOST が設定されているときだけ）",
        ],
    )


def validate_project_id(project_id: str) -> str:
    if not PROJECT_ID_PATTERN.match(project_id):
        raise GGError(
            "PROJECT_NOT_CONFIGURED",
            f"project_id の形式が不正: {project_id!r}",
            pattern=PROJECT_ID_PATTERN.pattern,
        )
    return project_id


def next_goal_id(existing_ids: Iterable[str]) -> str:
    numbers = [int(m.group(1)) for i in existing_ids if (m := GOAL_ID_PATTERN.match(i))]
    return f"GOAL-{max(numbers, default=0) + 1:03d}"


def validate_edge(source: Goal, target: Goal, relation: str) -> None:
    if source.id == target.id:
        raise GGError("INVALID_EDGE", "自己参照の Edge は作れない", goal_id=source.id)
    for goal in (source, target):
        if goal.status == "cancelled":
            raise GGError("INVALID_EDGE", "cancelled な Goal に Edge は作れない", goal_id=goal.id)
    if target.kind != "mini":
        raise GGError("INVALID_EDGE", "Edge の target は mini に限る", goal_id=target.id)
    if relation == "blocked_by" and source.kind != "mini":
        raise GGError("INVALID_EDGE", "blocked_by の source は mini に限る", goal_id=source.id)


def find_path(edges: Iterable[Edge], start: str, goal: str) -> list[str] | None:
    """relation を問わず start から goal への経路を返す。無ければ None。"""
    adjacency: dict[str, list[str]] = {}
    for edge in edges:
        adjacency.setdefault(edge.source_id, []).append(edge.target_id)
    previous: dict[str, str | None] = {start: None}
    queue = deque([start])
    while queue:
        node = queue.popleft()
        if node == goal:
            path = [node]
            while (prev := previous[path[-1]]) is not None:
                path.append(prev)
            return path[::-1]
        for nxt in adjacency.get(node, []):
            if nxt not in previous:
                previous[nxt] = node
                queue.append(nxt)
    return None


def unreachable_minis(goals: Mapping[str, Goal], edges: Iterable[Edge]) -> list[str]:
    """Root から cancelled でない Goal の requires を辿って届かない、cancelled でない mini。"""
    active = {gid for gid, g in goals.items() if g.status != "cancelled"}
    children: dict[str, list[str]] = {}
    for edge in edges:
        if edge.relation == "requires" and edge.source_id in active and edge.target_id in active:
            children.setdefault(edge.source_id, []).append(edge.target_id)
    roots = [gid for gid in active if goals[gid].kind == "root"]
    reached = set(roots)
    queue = deque(roots)
    while queue:
        for child in children.get(queue.popleft(), []):
            if child not in reached:
                reached.add(child)
                queue.append(child)
    return sorted(gid for gid in active if goals[gid].kind == "mini" and gid not in reached)


def unmet_requirements(goal_id: str, goals: Mapping[str, Goal], edges: Iterable[Edge]) -> list[str]:
    return sorted(
        e.target_id
        for e in edges
        if e.relation == "requires"
        and e.source_id == goal_id
        and goals[e.target_id].status != "verified"
    )


def goal_id_key(goal_id: str) -> tuple[int, str]:
    """id の番号部分を整数として比べる並べ替えの key（GOAL-999 < GOAL-1000）。"""
    m = GOAL_ID_PATTERN.match(goal_id)
    return (int(m.group(1)) if m else -1, goal_id)


def ready_goals(goals: Mapping[str, Goal], edges: Iterable[Edge]) -> list[Goal]:
    """open な mini のうち、requires の子と blocked_by の target がすべて verified なもの。"""
    # requires / blocked_by のどちらでも、target が未達なら source は進められない。
    # cancelled な Goal は Edge を持たない不変条件があるが、破れていても待たせ続けないよう数えない
    waiting = {e.source_id for e in edges if goals[e.target_id].status == "open"}
    return [
        g
        for g in sorted(goals.values(), key=lambda g: goal_id_key(g.id))
        if g.kind == "mini" and g.status == "open" and g.id not in waiting
    ]


# priority が既定（P2）より高い
EXPLICIT_PRIORITIES = ("P0", "P1")
HIGH_PRIORITY_LABEL = "high-priority"


def rank_candidates(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """next の候補の複製に reason を付け、priority → high-priority label → id の順に並べる。

    候補は `goal_id` `priority` `issues`（required / candidate だけ）`hints` を持つ。
    """
    ranked = []
    for candidate in candidates:
        c = dict(candidate)
        labeled = any(_has_high_priority_label(issue) for issue in c["issues"])
        c["reason"] = [
            reason
            for reason, applies in (
                ("ready", True),
                ("explicit_priority", c["priority"] in EXPLICIT_PRIORITIES),
                ("high_priority_label", labeled),
                ("hint", bool(c["hints"])),
            )
            if applies
        ]
        ranked.append(c)
    return sorted(
        ranked,
        key=lambda c: (
            c["priority"],
            "high_priority_label" not in c["reason"],
            goal_id_key(c["goal_id"]),
        ),
    )


def _has_high_priority_label(issue: Mapping[str, Any]) -> bool:
    """GitHub 上で open で、high-priority label（大文字小文字を区別しない）を持つ。未取得なら偽。"""
    info = issue.get("github")
    if not info or info.get("state") != "open":
        return False
    return any(
        isinstance(label, str) and label.lower() == HIGH_PRIORITY_LABEL
        for label in info.get("labels") or []
    )


def _log_data(event: Mapping[str, Any]) -> Mapping[str, Any]:
    data = event["payload"].get("data")
    return data if isinstance(data, Mapping) else {}


def unresolved_blockers(events: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """`data.blocker` を持つ fact のうち、`data.blocker_resolved` が id を指す Event の無いもの。

    解消の Event は type と goal_id を問わない。順序は入力のまま。
    """
    events = list(events)
    resolved = {
        ref
        for event in events
        if isinstance(ref := _log_data(event).get("blocker_resolved"), int)
        and not isinstance(ref, bool)
    }
    return [
        event
        for event in events
        if event["event_type"] == "fact"
        and "blocker" in _log_data(event)
        and event["id"] not in resolved
    ]


def verified_ancestors(
    start_ids: Iterable[str], goals: Mapping[str, Goal], edges: Iterable[Edge]
) -> list[str]:
    """start_ids から requires を逆向きに辿った祖先のうち verified なもの。

    start_ids 自身は含めない。
    """
    parents: dict[str, list[str]] = {}
    for edge in edges:
        if edge.relation == "requires":
            parents.setdefault(edge.target_id, []).append(edge.source_id)
    starts = set(start_ids)
    seen = set(starts)
    queue = deque(starts)
    found: list[str] = []
    while queue:
        for parent in parents.get(queue.popleft(), []):
            if parent not in seen:
                seen.add(parent)
                queue.append(parent)
                if goals[parent].status == "verified":
                    found.append(parent)
    return sorted(found)


def changes_between(before: Mapping[str, Any], after: Mapping[str, Any]) -> dict[str, Any]:
    return {
        key: {"from": before[key], "to": after[key]}
        for key in after
        if key in before and before[key] != after[key]
    }


@dataclass(frozen=True)
class VersionChange:
    """Timeline 上の 1 回の Goal 変更（to_version と field ごとの変更）。"""

    to_version: int
    changes: Mapping[str, Mapping[str, Any]]


def reconstruct_base(
    current: Mapping[str, Any], history: Sequence[VersionChange], expected_version: int
) -> tuple[dict[str, Any] | None, str | None]:
    """current から history を巻き戻し、expected_version 時点の Goal を作る。

    復元できない場合は (None, 理由) を返す。
    """
    actual = int(current["version"])
    if expected_version < 1 or expected_version >= actual:
        return None, f"expected_version {expected_version} は 1 以上 {actual} 未満でない"
    by_version = {h.to_version: h for h in history}
    needed = range(expected_version + 1, actual + 1)
    missing = [v for v in needed if v not in by_version]
    if missing:
        return None, f"version {missing} の変更が Timeline に無い"
    base = dict(current)
    for version in reversed(needed):
        for field, change in by_version[version].changes.items():
            base[field] = change["from"]
    base["version"] = expected_version
    base.pop("updated_at", None)
    return base, None
