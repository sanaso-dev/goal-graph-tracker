"""GitHub Issue を `gh` CLI で取得する。失敗の区別は docs/contract.md の「GitHub の取得」節。

本文とコメントは返さない（DB にも出力にも複製しない）。
"""

import json
import os
import re
import subprocess
from typing import Any

from goalgraph.domain import IssueRef
from goalgraph.errors import GGError

TIMEOUT_SECONDS = 20
# gh の未認証を表す exit code
_GH_EXIT_AUTH = 4
_HTTP_STATUS = re.compile(r"\(HTTP (\d{3})\)")
_DETAIL_LIMIT = 500


def allowed_hosts(owners: frozenset[str] | None = None) -> set[str]:
    """gh を呼んでよい host。gh は host ごとの token を送るので、任意の host には接続しない。"""
    hosts = {"github.com", os.environ.get("GH_HOST", "")}
    hosts.update(os.environ.get("GG_GITHUB_HOSTS", "").split(","))
    hosts.update(o.split("/", 1)[0] for o in owners or ())
    return {h.strip().lower() for h in hosts if h.strip()}


def fetch_issue(ref: IssueRef, owners: frozenset[str] | None = None) -> dict[str, Any]:
    """Issue の実行要否の判断材料を返す。取得できなければ GITHUB_* の GGError。

    owners は Project の github_owners。指定されていれば、そこに無い owner には接続しない。
    """
    if ref.host not in allowed_hosts(owners):
        raise _error(
            "GITHUB_HOST_NOT_ALLOWED",
            f"{ref.host} は許可されていない。GG_GITHUB_HOSTS に追加する",
            ref,
        )
    if owners is not None and f"{ref.host}/{ref.owner}" not in owners:
        raise _error(
            "GITHUB_OWNER_NOT_ALLOWED",
            f"{ref.host}/{ref.owner} は許可されていない。"
            f".goalgraph.toml の github_owners に追加する",
            ref,
        )
    try:
        result = subprocess.run(
            [
                "gh",
                "api",
                "--hostname",
                ref.host,
                f"repos/{ref.owner}/{ref.repo}/issues/{ref.number}",
            ],
            capture_output=True,
            encoding="utf-8",  # GitHub API の JSON は常に UTF-8（locale に依存しない）
            errors="replace",
            timeout=TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise _error("GITHUB_UNAVAILABLE", f"gh が {TIMEOUT_SECONDS} 秒で応答しない", ref) from None
    except OSError as e:  # gh が無い、実行できないなど。設定の問題で、再試行しても直らない
        raise _error("GITHUB_ERROR", f"gh CLI を起動できない: {e}", ref) from None
    if result.returncode != 0:
        raise _classify_failure(result.returncode, result.stderr, ref)
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError:
        raise _error("GITHUB_ERROR", "gh の出力が JSON でない", ref) from None
    if not isinstance(data, dict):
        raise _error("GITHUB_ERROR", "gh の出力が JSON object でない", ref)
    if data.get("pull_request") is not None:
        raise _error("GITHUB_NOT_ISSUE", f"{ref} は Pull Request", ref)
    try:
        return {
            "title": data.get("title"),
            "state": data.get("state"),
            "state_reason": data.get("state_reason"),
            "labels": [label.get("name") for label in data.get("labels") or []],
            "assignees": [user.get("login") for user in data.get("assignees") or []],
            "url": data.get("html_url"),
        }
    except (AttributeError, TypeError):
        raise _error("GITHUB_ERROR", "gh の出力が Issue の形でない", ref) from None


def _classify_failure(returncode: int, stderr: str, ref: IssueRef) -> GGError:
    if returncode == _GH_EXIT_AUTH:
        return _error("GITHUB_AUTH", f"gh が {ref.host} に認証されていない", ref)
    m = _HTTP_STATUS.search(stderr)
    if m is None:  # HTTP 応答を得られていない（接続失敗など）
        return _error("GITHUB_UNAVAILABLE", f"{ref.host} に接続できない", ref, stderr)
    status = int(m.group(1))
    if status == 403 and "rate limit" in stderr.lower():
        return _error("GITHUB_UNAVAILABLE", "GitHub の rate limit に達している", ref, stderr)
    if status in (401, 403):
        return _error("GITHUB_AUTH", f"{ref} を読む権限が無い（HTTP {status}）", ref)
    if status == 404:
        return _error("GITHUB_NOT_FOUND", f"{ref} が存在しないか、読む権限が無い", ref)
    if status == 410:
        return _error("GITHUB_GONE", f"{ref} は削除されているか、repo の Issues が無効", ref)
    if status == 429 or status >= 500:
        return _error("GITHUB_UNAVAILABLE", f"GitHub が一時的に応答しない（HTTP {status}）", ref)
    return _error("GITHUB_ERROR", f"Issue を取得できない（HTTP {status}）", ref, stderr)


def _error(code: str, message: str, ref: IssueRef, stderr: str | None = None) -> GGError:
    details: dict[str, Any] = {"issue": str(ref)}
    if stderr:
        details["detail"] = stderr.strip()[:_DETAIL_LIMIT]
    return GGError(code, message, **details)
