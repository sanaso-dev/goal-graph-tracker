"""Issue 関連付け（docs/contract.md の「Issue 関連付け」節）。`gh` は PATH 上の偽物に差し替える。"""

import json
import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from goalgraph import cli, github
from goalgraph.domain import IssueRef
from tests.conftest import GG, TEST_DATABASE_URL, Result
from tests.fake_gh import HOST, REPO, FakeGH
from tests.fake_gh import issue_body as _issue


@pytest.fixture
def goals(gg: GG) -> None:
    """Root GOAL-001 と mini GOAL-002。"""
    gg("goal", "add", "--kind", "root", "--title", "root")
    gg("goal", "add", "--title", "認証 API が動作する", "--acceptance", "pytest PASS")


def _link(gg: GG, number: int, relation: str, *extra: str) -> dict[str, Any]:
    return gg(
        "issue", "link", "GOAL-002", "--github", f"{REPO}#{number}", "--relation", relation, *extra
    )


def _issue_events(gg: GG) -> list[dict[str, Any]]:
    return [e["payload"] for e in gg("log", "list", "GOAL-002", "--type", "issue_linked")["events"]]


# ---- link ----


@pytest.mark.usefixtures("goals")
def test_link_stores_reference_and_records_event(gg: GG, fake_gh: FakeGH) -> None:
    fake_gh.respond(101)

    out = _link(gg, 101, "candidate")

    assert out["link"] == {
        "goal_id": "GOAL-002",
        "issue": f"{REPO}#101",
        "repository": REPO,
        "number": 101,
        "relation": "candidate",
    }
    assert out["changed"] is True
    assert _issue_events(gg) == [
        {
            "action": "linked",
            "issue": f"{REPO}#101",
            "from_relation": None,
            "to_relation": "candidate",
            "reason": None,
        }
    ]


@pytest.mark.usefixtures("goals")
@pytest.mark.parametrize(
    "ref",
    [
        "GHE.example.com/Org/Repo#7",
        "https://ghe.example.com/org/repo/issues/7",
        "https://ghe.example.com/org/repo/issues/7/?x=1#issuecomment-1",
        "ghe.example.com/org/repo#007",
    ],
)
def test_link_normalizes_reference(gg: GG, fake_gh: FakeGH, ref: str) -> None:
    fake_gh.respond(7)

    out = gg("issue", "link", "GOAL-002", "--github", ref, "--relation", "required")

    assert out["link"]["issue"] == f"{REPO}#7"


@pytest.mark.usefixtures("goals")
def test_short_reference_uses_gh_host(
    gg: GG, fake_gh: FakeGH, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GH_HOST", HOST)
    fake_gh.respond(8)

    out = gg("issue", "link", "GOAL-002", "--github", "org/repo#8", "--relation", "required")

    assert out["link"]["issue"] == f"{REPO}#8"


@pytest.mark.usefixtures("goals")
def test_short_reference_without_gh_host_is_usage(
    run: Callable[..., Result], fake_gh: FakeGH
) -> None:
    """host を推測して別の Issue を関連付けない（GOAL.md §18.9）。"""
    code, out = run("issue", "link", "GOAL-002", "--github", "org/repo#8", "--relation", "required")

    assert (code, out["error"]) == (2, "USAGE")
    assert fake_gh.calls() == []


@pytest.mark.usefixtures("goals")
@pytest.mark.parametrize("gh_host", ["https://ghe.example.com", "ghe.example.com/", "a/b"])
def test_invalid_gh_host_is_usage(
    run: Callable[..., Result], fake_gh: FakeGH, monkeypatch: pytest.MonkeyPatch, gh_host: str
) -> None:
    monkeypatch.setenv("GH_HOST", gh_host)

    code, out = run("issue", "link", "GOAL-002", "--github", "org/repo#1", "--relation", "required")

    assert (code, out["error"]) == (2, "USAGE")
    assert fake_gh.calls() == []


@pytest.mark.usefixtures("goals")
@pytest.mark.parametrize(
    "ref",
    [
        "org/repo",
        "h/org/repo#0",
        "h/org/repo#x",
        "h/org/repo#2147483648",
        pytest.param("h/org/repo#" + "1" * 5000, id="huge-number"),
        "a/b/c/d#1",
        "https://h/o/r/pull/1",
        "h/../repo#1",
        "h/org/.#1",
        "",
    ],
)
def test_invalid_reference_is_usage(run: Callable[..., Result], fake_gh: FakeGH, ref: str) -> None:
    code, out = run("issue", "link", "GOAL-002", "--github", ref, "--relation", "required")

    assert (code, out["error"]) == (2, "USAGE")
    assert fake_gh.calls() == []


@pytest.mark.usefixtures("goals")
def test_same_issue_can_link_to_multiple_goals(gg: GG, fake_gh: FakeGH) -> None:
    gg("goal", "add", "--title", "B")
    fake_gh.respond(1)

    _link(gg, 1, "required")
    gg("issue", "link", "GOAL-003", "--github", f"{REPO}#1", "--relation", "deferred")

    links = gg("issue", "list", "--no-fetch")["links"]
    assert [(lk["goal_id"], lk["relation"]) for lk in links] == [
        ("GOAL-002", "required"),
        ("GOAL-003", "deferred"),
    ]


@pytest.mark.usefixtures("goals")
def test_relinking_with_same_relation_is_noop(gg: GG, fake_gh: FakeGH) -> None:
    fake_gh.respond(1)
    _link(gg, 1, "required")

    out = _link(gg, 1, "required")

    assert out["changed"] is False
    assert len(_issue_events(gg)) == 1
    assert len(fake_gh.calls()) == 1


@pytest.mark.usefixtures("goals")
def test_required_issue_no_longer_needed_changes_relation_with_reason(
    gg: GG, fake_gh: FakeGH
) -> None:
    """GOAL.md §18.17: required Issue が不要になったら関連付けを変更し理由を記録する。"""
    fake_gh.respond(101)
    fake_gh.respond(102)
    _link(gg, 101, "required")
    _link(gg, 102, "candidate")

    out = _link(gg, 101, "deferred", "--reason", "既存 API の再利用で達成できる")

    assert (out["changed"], out["link"]["relation"]) == (True, "deferred")
    assert _issue_events(gg)[0] == {
        "action": "relation_changed",
        "issue": f"{REPO}#101",
        "from_relation": "required",
        "to_relation": "deferred",
        "reason": "既存 API の再利用で達成できる",
    }


@pytest.mark.usefixtures("goals")
def test_relation_change_does_not_call_github(gg: GG, fake_gh: FakeGH) -> None:
    fake_gh.respond(1)
    _link(gg, 1, "required")
    fake_gh.respond(1, exit=1, stderr="error connecting to ghe.example.com")

    out = _link(gg, 1, "deferred", "--reason", "後回し")

    assert out["changed"] is True
    assert len(fake_gh.calls()) == 1


@pytest.mark.usefixtures("goals")
def test_link_to_missing_goal_is_not_found(run: Callable[..., Result], fake_gh: FakeGH) -> None:
    code, out = run("issue", "link", "GOAL-099", "--github", f"{REPO}#1", "--relation", "required")

    assert (code, out["error"]) == (1, "NOT_FOUND")
    assert fake_gh.calls() == []


@pytest.mark.usefixtures("goals")
def test_new_link_to_cancelled_goal_is_rejected(
    gg: GG, run: Callable[..., Result], fake_gh: FakeGH
) -> None:
    fake_gh.respond(1)
    fake_gh.respond(2)
    _link(gg, 1, "required")
    gg("goal", "cancel", "GOAL-002", "--expect-version", "1", "--reason", "不要")

    code, out = run("issue", "link", "GOAL-002", "--github", f"{REPO}#2", "--relation", "required")
    changed = _link(gg, 1, "deferred", "--reason", "Goal を cancel した")

    assert (code, out["error"]) == (1, "INVALID_TRANSITION")
    assert changed["changed"] is True


@pytest.mark.usefixtures("goals")
def test_relation_change_requires_reason(
    gg: GG, run: Callable[..., Result], fake_gh: FakeGH
) -> None:
    fake_gh.respond(1)
    _link(gg, 1, "required")

    code, out = run("issue", "link", "GOAL-002", "--github", f"{REPO}#1", "--relation", "deferred")

    assert (code, out["error"]) == (2, "USAGE")
    assert gg("issue", "list", "--no-fetch")["links"][0]["relation"] == "required"


@pytest.mark.usefixtures("goals")
def test_root_goal_can_have_issues(gg: GG, fake_gh: FakeGH) -> None:
    fake_gh.respond(1)

    out = gg("issue", "link", "GOAL-001", "--github", f"{REPO}#1", "--relation", "candidate")

    assert out["changed"] is True


# ---- GitHub の取得失敗 ----


@pytest.mark.usefixtures("goals")
@pytest.mark.parametrize(
    ("exit", "body", "stderr", "error"),
    [
        (4, None, "To get started with GitHub CLI, please run:  gh auth login", "GITHUB_AUTH"),
        (1, {"message": "Bad credentials"}, "gh: Bad credentials (HTTP 401)", "GITHUB_AUTH"),
        (1, {"message": "Forbidden"}, "gh: Forbidden (HTTP 403)", "GITHUB_AUTH"),
        (
            1,
            {"message": "API rate limit exceeded for user"},
            "gh: API rate limit exceeded for user (HTTP 403)",
            "GITHUB_UNAVAILABLE",
        ),
        (1, {"message": "Not Found"}, "gh: Not Found (HTTP 404)", "GITHUB_NOT_FOUND"),
        (1, {"message": "deleted"}, "gh: This issue was deleted (HTTP 410)", "GITHUB_GONE"),
        (1, None, "error connecting to ghe.example.com", "GITHUB_UNAVAILABLE"),
        (1, {"message": "x"}, "gh: Server Error (HTTP 502)", "GITHUB_UNAVAILABLE"),
        (1, {"message": "x"}, "gh: Too Many Requests (HTTP 429)", "GITHUB_UNAVAILABLE"),
        (1, {"message": "x"}, "gh: Unprocessable (HTTP 422)", "GITHUB_ERROR"),
        (0, "not json", "", "GITHUB_ERROR"),
        (0, {"title": "t", "labels": ["not-an-object"]}, "", "GITHUB_ERROR"),
    ],
)
def test_github_failure_is_classified_and_db_is_unchanged(
    gg: GG,
    run: Callable[..., Result],
    fake_gh: FakeGH,
    exit: int,
    body: Any,
    stderr: str,
    error: str,
) -> None:
    """GOAL.md §18.9 / §18.17: 取得失敗を区別し、DB の関連付けを壊さない。"""
    fake_gh.respond(1)
    _link(gg, 1, "required")
    fake_gh.respond(2, exit=exit, body=body, stderr=stderr)

    code, out = run("issue", "link", "GOAL-002", "--github", f"{REPO}#2", "--relation", "required")

    assert (code, out["error"]) == (1, error)
    assert out["issue"] == f"{REPO}#2"
    links = gg("issue", "list", "--no-fetch")["links"]
    assert [(lk["number"], lk["relation"]) for lk in links] == [(1, "required")]
    assert len(_issue_events(gg)) == 1


@pytest.mark.usefixtures("goals")
def test_pull_request_is_rejected(run: Callable[..., Result], fake_gh: FakeGH) -> None:
    fake_gh.respond(3, body=_issue(3, pull_request={"url": "x"}))

    code, out = run("issue", "link", "GOAL-002", "--github", f"{REPO}#3", "--relation", "required")

    assert (code, out["error"]) == (1, "GITHUB_NOT_ISSUE")


@pytest.mark.usefixtures("goals")
def test_missing_gh_is_error(
    run: Callable[..., Result], fake_gh: FakeGH, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "gh").unlink()

    code, out = run("issue", "link", "GOAL-002", "--github", f"{REPO}#1", "--relation", "required")

    assert (code, out["error"]) == (1, "GITHUB_ERROR")


@pytest.mark.usefixtures("goals")
def test_gh_without_execute_permission_is_error(
    run: Callable[..., Result], fake_gh: FakeGH, tmp_path: Path
) -> None:
    (tmp_path / "gh").chmod(0o644)

    code, out = run("issue", "link", "GOAL-002", "--github", f"{REPO}#1", "--relation", "required")

    assert (code, out["error"]) == (1, "GITHUB_ERROR")


@pytest.mark.usefixtures("goals")
def test_host_not_in_allowlist_is_never_contacted(
    run: Callable[..., Result], fake_gh: FakeGH, monkeypatch: pytest.MonkeyPatch
) -> None:
    """gh は host ごとの token を送るので、Issue 本文などから来た任意の host に接続しない。"""
    monkeypatch.delenv("GG_GITHUB_HOSTS")

    code, out = run(
        "issue",
        "link",
        "GOAL-002",
        "--github",
        "https://evil.example/o/r/issues/1",
        "--relation",
        "required",
    )

    assert (code, out["error"]) == (1, "GITHUB_HOST_NOT_ALLOWED")
    assert fake_gh.calls() == []


@pytest.mark.usefixtures("goals")
@pytest.mark.parametrize("env", ["GH_HOST", "GG_GITHUB_HOSTS"])
def test_host_is_allowed_by_gh_host_or_gg_github_hosts(
    gg: GG, fake_gh: FakeGH, monkeypatch: pytest.MonkeyPatch, env: str
) -> None:
    monkeypatch.delenv("GG_GITHUB_HOSTS")
    monkeypatch.setenv(env, HOST)
    fake_gh.respond(1)

    assert _link(gg, 1, "required")["changed"] is True


def _in_repo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, project: str, owners: list[str]
) -> Callable[..., Result]:
    """github_owners を書いた .goalgraph.toml の Git リポジトリで、--project なしで gg を呼ぶ。"""
    # fake_gh は PATH を差し替えるので、git の場所を PATH に足し戻す（Project の解決に git を使う）
    git = shutil.which("git") or shutil.which(
        "git", path="/usr/bin:/usr/local/bin:/opt/homebrew/bin"
    )
    assert git is not None
    monkeypatch.setenv("PATH", f"{os.environ['PATH']}:{Path(git).parent}")
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run([git, "init", "-q", str(repo)], check=True)
    (repo / ".goalgraph.toml").write_text(
        f"project_id = {json.dumps(project)}\ngithub_owners = {json.dumps(owners)}\n"
    )
    monkeypatch.chdir(repo)
    return lambda *argv: cli.run([*argv, "--actor", "tester"], TEST_DATABASE_URL)


@pytest.mark.usefixtures("goals")
def test_owner_not_in_github_owners_is_never_contacted(
    project: str, fake_gh: FakeGH, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """許可した host でも、github_owners に無い owner の Issue には接続しない。"""
    run_in_repo = _in_repo(tmp_path, monkeypatch, project, [f"{HOST}/other-org"])

    code, out = run_in_repo(
        "issue", "link", "GOAL-002", "--github", f"{REPO}#1", "--relation", "required"
    )

    assert (code, out["error"]) == (1, "GITHUB_OWNER_NOT_ALLOWED")
    assert fake_gh.calls() == []


@pytest.mark.usefixtures("goals")
def test_github_owners_also_allows_its_host(
    project: str, fake_gh: FakeGH, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """github_owners の host は GG_GITHUB_HOSTS に無くても許可する。大小文字は区別しない。"""
    monkeypatch.delenv("GG_GITHUB_HOSTS")
    run_in_repo = _in_repo(tmp_path, monkeypatch, project, ["github.com/x", f"{HOST.upper()}/ORG"])
    fake_gh.respond(1)

    code, out = run_in_repo(
        "issue", "link", "GOAL-002", "--github", f"{REPO}#1", "--relation", "required"
    )

    assert code == 0, out
    assert out["changed"] is True


@pytest.mark.usefixtures("goals")
def test_existing_link_outside_owners_is_listed_without_fetch_and_can_be_unlinked(
    gg: GG, project: str, fake_gh: FakeGH, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_gh.respond(1)
    _link(gg, 1, "required")
    run_in_repo = _in_repo(tmp_path, monkeypatch, project, [f"{HOST}/other-org"])
    calls_before = len(fake_gh.calls())

    _, listed = run_in_repo("issue", "list", "GOAL-002")
    _, changed = run_in_repo(
        "issue",
        "link",
        "GOAL-002",
        "--github",
        f"{REPO}#1",
        "--relation",
        "deferred",
        "--reason",
        "範囲外",
    )
    _, removed = run_in_repo(
        "issue", "unlink", "GOAL-002", "--github", f"{REPO}#1", "--reason", "範囲外"
    )

    assert listed["links"][0]["github"] is None
    assert listed["links"][0]["github_error"]["error"] == "GITHUB_OWNER_NOT_ALLOWED"
    assert changed["changed"] is True
    assert removed["removed"] is True
    assert len(fake_gh.calls()) == calls_before


def test_invalid_github_owners_is_rejected(
    project: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_in_repo = _in_repo(tmp_path, monkeypatch, project, ["no-owner"])

    code, out = run_in_repo("show")

    assert (code, out["error"]) == (1, "PROJECT_NOT_CONFIGURED")


@pytest.mark.usefixtures("goals")
def test_non_ascii_title_is_decoded_as_utf8(
    gg: GG, fake_gh: FakeGH, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYTHONIOENCODING", "latin-1")
    monkeypatch.setenv("LC_ALL", "C")
    fake_gh.respond(1, body=_issue(1, title="認証 API を実装する"))
    _link(gg, 1, "required")

    links = gg("issue", "list", "GOAL-002")["links"]

    assert links[0]["github"]["title"] == "認証 API を実装する"


# ---- unlink ----


@pytest.mark.usefixtures("goals")
def test_unlink_removes_link_and_records_reason(gg: GG, fake_gh: FakeGH) -> None:
    fake_gh.respond(1)
    _link(gg, 1, "candidate")

    out = gg("issue", "unlink", "GOAL-002", "--github", f"{REPO}#1", "--reason", "無関係だった")

    assert out["removed"] is True
    assert gg("issue", "list", "--no-fetch")["links"] == []
    assert _issue_events(gg)[0] == {
        "action": "unlinked",
        "issue": f"{REPO}#1",
        "from_relation": "candidate",
        "to_relation": None,
        "reason": "無関係だった",
    }
    assert len(fake_gh.calls()) == 1


@pytest.mark.usefixtures("goals")
def test_unlink_requires_reason(run: Callable[..., Result], fake_gh: FakeGH) -> None:
    code, out = run("issue", "unlink", "GOAL-002", "--github", f"{REPO}#1")

    assert (code, out["error"]) == (2, "USAGE")


@pytest.mark.usefixtures("goals")
def test_unlink_missing_link_is_link_not_found(run: Callable[..., Result], fake_gh: FakeGH) -> None:
    code, out = run("issue", "unlink", "GOAL-002", "--github", f"{REPO}#1", "--reason", "r")

    assert (code, out["error"]) == (1, "LINK_NOT_FOUND")


# ---- list ----


@pytest.mark.usefixtures("goals")
def test_list_returns_decision_info_without_body(gg: GG, fake_gh: FakeGH) -> None:
    fake_gh.respond(1)
    _link(gg, 1, "required")

    links = gg("issue", "list", "GOAL-002")["links"]

    assert links[0]["github"] == {
        "title": "Issue 1",
        "state": "open",
        "state_reason": None,
        "labels": ["high-priority"],
        "assignees": ["alice"],
        "url": f"https://{REPO}/issues/1",
    }
    assert "body" not in json.dumps(links)


@pytest.mark.usefixtures("goals")
def test_list_reports_fetch_failure_per_issue(gg: GG, fake_gh: FakeGH) -> None:
    fake_gh.respond(1)
    fake_gh.respond(2)
    _link(gg, 1, "required")
    _link(gg, 2, "candidate")
    fake_gh.respond(2, exit=1, stderr="error connecting to ghe.example.com")

    links = gg("issue", "list", "GOAL-002")["links"]

    assert links[0]["github"]["title"] == "Issue 1"
    assert links[1]["github"] is None
    assert links[1]["github_error"]["error"] == "GITHUB_UNAVAILABLE"


@pytest.mark.usefixtures("goals")
def test_list_fetches_each_issue_once(gg: GG, fake_gh: FakeGH) -> None:
    gg("goal", "add", "--title", "B")
    fake_gh.respond(1)
    _link(gg, 1, "required")
    gg("issue", "link", "GOAL-003", "--github", f"{REPO}#1", "--relation", "candidate")
    before = len(fake_gh.calls())

    links = gg("issue", "list")["links"]

    assert [lk["github"]["title"] for lk in links] == ["Issue 1", "Issue 1"]
    assert len(fake_gh.calls()) - before == 1


@pytest.mark.usefixtures("goals")
def test_list_stops_calling_unavailable_host(gg: GG, fake_gh: FakeGH) -> None:
    for n in (1, 2, 3):
        fake_gh.respond(n)
        _link(gg, n, "candidate")
    for n in (1, 2, 3):
        fake_gh.respond(n, exit=1, stderr="error connecting to ghe.example.com")
    before = len(fake_gh.calls())

    links = gg("issue", "list", "GOAL-002")["links"]

    assert [lk["github_error"]["error"] for lk in links] == ["GITHUB_UNAVAILABLE"] * 3
    assert len(fake_gh.calls()) - before == 1


@pytest.mark.usefixtures("goals")
def test_list_keeps_fetching_other_repos_after_forbidden(gg: GG, fake_gh: FakeGH) -> None:
    """403 は repo 単位（SSO や権限）でも起きるので、同じ host の他の Issue の取得を止めない。"""
    for n in (1, 2):
        fake_gh.respond(n)
        _link(gg, n, "candidate")
    fake_gh.respond(1, exit=1, body={"message": "Forbidden"}, stderr="gh: Forbidden (HTTP 403)")

    links = gg("issue", "list", "GOAL-002")["links"]

    assert links[0]["github_error"]["error"] == "GITHUB_AUTH"
    assert links[1]["github"]["title"] == "Issue 2"


@pytest.mark.usefixtures("goals")
def test_list_of_missing_goal_is_not_found(run: Callable[..., Result], fake_gh: FakeGH) -> None:
    code, out = run("issue", "list", "GOAL-099")

    assert (code, out["error"]) == (1, "NOT_FOUND")


# ---- verify との関係（GOAL.md §18.17） ----


@pytest.mark.usefixtures("goals")
def test_goal_can_be_verified_with_open_issues_left(gg: GG, fake_gh: FakeGH) -> None:
    fake_gh.respond(101)
    fake_gh.respond(102)
    _link(gg, 101, "required")
    _link(gg, 102, "candidate")

    out = gg("goal", "verify", "GOAL-002", "--expect-version", "1", "--evidence", "pytest PASS")

    assert out["goal"]["status"] == "verified"
    assert out["required_issues"] == [f"{REPO}#101"]
    assert len(fake_gh.calls()) == 2


@pytest.mark.usefixtures("goals")
def test_goal_without_issues_can_be_verified_directly(gg: GG, fake_gh: FakeGH) -> None:
    out = gg("goal", "verify", "GOAL-002", "--expect-version", "1", "--evidence", "pytest PASS")

    assert out["goal"]["status"] == "verified"
    assert out["required_issues"] == []
    assert fake_gh.calls() == []


# ---- 並行性（gh は Project lock の外で呼ぶ） ----


@pytest.mark.usefixtures("goals")
def test_github_fetch_does_not_hold_project_lock(
    run: Callable[..., Result], monkeypatch: pytest.MonkeyPatch
) -> None:
    """gh の応答待ちの間に別の変更系 command が完了でき、その変更を lock 取得後に再検査する。"""
    concurrent: list[Result] = []

    def fetch_while_goal_is_cancelled(ref: IssueRef, owners: Any = None) -> dict[str, Any]:
        concurrent.append(
            run("goal", "cancel", "GOAL-002", "--expect-version", "1", "--reason", "並行")
        )
        return {}

    monkeypatch.setattr(github, "fetch_issue", fetch_while_goal_is_cancelled)

    code, out = run("issue", "link", "GOAL-002", "--github", f"{REPO}#1", "--relation", "required")

    assert concurrent[0][0] == 0, concurrent[0]
    assert (code, out["error"]) == (1, "INVALID_TRANSITION")


@pytest.mark.usefixtures("goals")
def test_concurrent_new_link_becomes_relation_change(
    gg: GG, run: Callable[..., Result], monkeypatch: pytest.MonkeyPatch
) -> None:
    def fetch_while_linked_elsewhere(ref: IssueRef, owners: Any = None) -> dict[str, Any]:
        monkeypatch.setattr(github, "fetch_issue", lambda ref, owners=None: {})
        assert (
            run("issue", "link", "GOAL-002", "--github", str(ref), "--relation", "candidate")[0]
            == 0
        )
        return {}

    monkeypatch.setattr(github, "fetch_issue", fetch_while_linked_elsewhere)

    out = _link(gg, 1, "required", "--reason", "並行して関連付けられていた")

    assert out["changed"] is True
    assert [e["action"] for e in _issue_events(gg)] == ["relation_changed", "linked"]
