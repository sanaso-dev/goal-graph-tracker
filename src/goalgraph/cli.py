"""`gg` CLI エントリーポイント。入出力は常に 1 つの JSON object（docs/contract.md の「CLI」節）。"""

import argparse
import json
import os
import sys
from collections.abc import Sequence
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any, NoReturn

import psycopg
from psycopg import errors as pg_errors
from psycopg.conninfo import conninfo_to_dict

from goalgraph import config, connection, domain, gitinfo, service
from goalgraph.domain import Edge
from goalgraph.errors import GGError

# 1 文の実行時間の上限（advisory lock 待ちを含む）
STATEMENT_TIMEOUT_MS = 30_000
# DB を変更しない command。1 つの snapshot で読むため REPEATABLE READ READ ONLY で実行する
READ_ONLY_COMMANDS = frozenset(
    {
        ("goal", "show"),
        ("goal", "list"),
        ("edge", "list"),
        ("issue", "list"),
        ("show", None),
        ("ready", None),
        ("next", None),
        ("log", "list"),
        ("blockers", None),
        ("brief", None),
    }
)


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        raise GGError("USAGE", message)


def _positive_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"整数でない: {value!r}") from None
    if number < 1:
        raise argparse.ArgumentTypeError(f"1 以上でない: {value}")
    return number


def _non_blank(value: str) -> str:
    if not value.strip():
        raise argparse.ArgumentTypeError("空にできない")
    return value


def _json_object(value: str) -> dict[str, Any]:
    try:
        data = json.loads(value)
    except json.JSONDecodeError as e:
        raise argparse.ArgumentTypeError(f"JSON として読めない: {e}") from None
    if not isinstance(data, dict):
        raise argparse.ArgumentTypeError("JSON object でない")
    return data


def _version() -> str:
    # package として install されていなくても --version 以外の command を壊さない
    try:
        return version("goalgraph")
    except PackageNotFoundError:
        return "unknown"


def _contract_path() -> str:
    # src/goalgraph/cli.py から goal-graph リポジトリの root をたどる（bin/gg と同じく実体パス）
    path = Path(__file__).resolve().parents[2] / "docs" / "contract.md"
    return str(path) if path.is_file() else "goal-graph リポジトリの docs/contract.md"


def _build_parser() -> _Parser:
    common = _Parser(add_help=False)
    common.add_argument("--project", help="project_id を明示する（通常は .goalgraph.toml）")
    common.add_argument("--actor")
    common.add_argument("--json", action="store_true", help="互換用。出力は常に JSON")

    parser = _Parser(
        prog="gg",
        description="Lightweight Goal Graph CLI。出力は常に JSON",
        formatter_class=argparse.RawDescriptionHelpFormatter,  # contract.md のパスを折り返さない
        epilog=f"出力の JSON の形、エラー、意味論は {_contract_path()} を参照",
    )
    parser.add_argument("--version", action="version", version=f"gg {_version()}")
    sub = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)

    def command(group: Any, name: str, help: str) -> _Parser:
        p: _Parser = group.add_parser(name, parents=[common], help=help, description=help)
        return p

    def group(name: str, help: str) -> Any:
        return sub.add_parser(name, help=help, description=help).add_subparsers(
            dest="action", required=True, parser_class=_Parser
        )

    goal = group("goal", "Goal の作成・参照・状態遷移")

    p = command(goal, "add", "Goal を作る（既定は Root に requires される mini）")
    p.add_argument("--title", required=True)
    p.add_argument("--kind", choices=domain.KINDS, default="mini")
    p.add_argument("--parent")
    p.add_argument("--description", default="")
    p.add_argument("--acceptance", default="")
    p.add_argument("--priority", choices=domain.PRIORITIES, default="P2")

    p = command(goal, "show", "Goal を 1 つ表示する")
    target = p.add_mutually_exclusive_group(required=True)
    target.add_argument("goal_id", nargs="?")
    target.add_argument("--root", action="store_true")

    p = command(goal, "list", "Goal の一覧")
    p.add_argument("--status", choices=domain.STATUSES)
    p.add_argument("--kind", choices=domain.KINDS)

    p = command(goal, "update", "Goal の field を変更する")
    p.add_argument("goal_id")
    p.add_argument("--expect-version", type=_positive_int, required=True)
    p.add_argument("--title")
    p.add_argument("--description")
    p.add_argument("--acceptance")
    p.add_argument("--priority", choices=domain.PRIORITIES)
    p.add_argument("--reason")

    p = command(goal, "verify", "検証の根拠を付けて verified にする")
    p.add_argument("goal_id")
    p.add_argument("--expect-version", type=_positive_int, required=True)
    p.add_argument("--evidence", type=_non_blank, required=True)
    p.add_argument("--method")
    p.add_argument("--repository")
    p.add_argument("--commit")

    transitions = {
        "invalidate": "verified を open に戻す（祖先も連鎖して戻る）",
        "cancel": "不要になった mini を cancelled にする",
        "reopen": "cancelled を open に戻す",
    }
    for name, help in transitions.items():
        p = command(goal, name, help)
        p.add_argument("goal_id")
        p.add_argument("--expect-version", type=_positive_int, required=True)
        p.add_argument("--reason", required=True)
        if name == "reopen":
            p.add_argument("--parent")

    edge = group("edge", "Goal 間の requires / blocked_by")
    for name, help in (("add", "Edge を追加する"), ("remove", "Edge を削除する")):
        p = command(edge, name, help)
        p.add_argument("source_id")
        p.add_argument("target_id")
        p.add_argument("--relation", choices=domain.RELATIONS, required=True)
        p.add_argument("--reason")
    p = command(edge, "list", "Edge の一覧")
    p.add_argument("goal_id", nargs="?")

    issue = group("issue", "GitHub Issue の関連付け")
    p = command(issue, "link", "関連付けを作る、または relation を変える")
    p.add_argument("goal_id")
    p.add_argument("--github", required=True)
    p.add_argument("--relation", choices=domain.ISSUE_RELATIONS, required=True)
    p.add_argument("--reason")
    p = command(issue, "unlink", "関連付けを削除する")
    p.add_argument("goal_id")
    p.add_argument("--github", required=True)
    p.add_argument("--reason", required=True)
    p = command(issue, "list", "関連付けと GitHub 上の状態の一覧")
    p.add_argument("goal_id", nargs="?")
    p.add_argument("--no-fetch", action="store_true", help="gh で Issue の情報を取得しない")

    p = command(sub, "show", "Current View（ID 無し: Project 全体、ID 有り: Goal と隣接 Goal）")
    p.add_argument("goal_id", nargs="?")

    command(sub, "ready", "依存から着手できる mini の一覧")
    p = command(sub, "next", "ready のうち優先する候補と理由")
    p.add_argument("--limit", type=_positive_int, default=5)
    p.add_argument("--no-fetch", action="store_true", help="gh で Issue の情報を取得しない")

    log = group("log", "Timeline（fact / hint / decision / result）")
    p = command(log, "add", "Timeline に記録する")
    p.add_argument("goal_id", nargs="?")
    p.add_argument("--type", dest="log_type", choices=domain.LOG_TYPES, required=True)
    p.add_argument("--message", required=True)
    p.add_argument("--data", type=_json_object)
    p = command(log, "list", "Timeline を新しい順に読む")
    p.add_argument("goal_id", nargs="?")
    p.add_argument("--type", dest="event_type")
    p.add_argument("--limit", type=_positive_int, default=50)

    p = command(sub, "blockers", "未解決の Blocker（blocker_resolved で解消されていない fact）")
    p.add_argument("goal_id", nargs="?")

    command(
        sub, "brief", "Root モードの状態の復元に使う要約（Goal、ready、Blocker、直近の Timeline）"
    )

    return parser


def _dispatch(ctx: service.Context, args: argparse.Namespace) -> dict[str, Any]:
    match (args.command, getattr(args, "action", None)):
        case ("goal", "add"):
            return service.add_goal(
                ctx,
                kind=args.kind,
                title=args.title,
                description=args.description,
                acceptance_criteria=args.acceptance,
                priority=args.priority,
                parent_id=args.parent,
            )
        case ("goal", "show"):
            return service.show_goal(ctx, args.goal_id, args.root)
        case ("goal", "list"):
            return service.list_goals(ctx, args.status, args.kind)
        case ("goal", "update"):
            fields = {
                name: value
                for name, value in (
                    ("title", args.title),
                    ("description", args.description),
                    ("acceptance_criteria", args.acceptance),
                    ("priority", args.priority),
                )
                if value is not None
            }
            if not fields:
                raise GGError("USAGE", "変更する field を 1 つ以上指定する")
            return service.update_goal(ctx, args.goal_id, args.expect_version, fields, args.reason)
        case ("goal", "verify"):
            return service.verify_goal(
                ctx,
                args.goal_id,
                args.expect_version,
                evidence=args.evidence,
                method=args.method,
                repository=args.repository or gitinfo.origin_url(),
                commit=args.commit or gitinfo.head_commit(),
                worktree_dirty=None if args.commit else gitinfo.is_dirty(),
            )
        case ("goal", "invalidate"):
            return service.invalidate_goal(ctx, args.goal_id, args.expect_version, args.reason)
        case ("goal", "cancel"):
            return service.cancel_goal(ctx, args.goal_id, args.expect_version, args.reason)
        case ("goal", "reopen"):
            return service.reopen_goal(
                ctx, args.goal_id, args.expect_version, args.reason, args.parent
            )
        case ("edge", "add"):
            edge = Edge(args.source_id, args.target_id, args.relation)
            return service.add_edge(ctx, edge, args.reason)
        case ("edge", "remove"):
            edge = Edge(args.source_id, args.target_id, args.relation)
            return service.remove_edge(ctx, edge, args.reason)
        case ("edge", "list"):
            return service.list_edges(ctx, args.goal_id)
        case ("issue", "link"):
            return service.link_issue(ctx, args.goal_id, args.issue_ref, args.relation, args.reason)
        case ("issue", "unlink"):
            return service.unlink_issue(ctx, args.goal_id, args.issue_ref, args.reason)
        case ("issue", "list"):
            return service.list_issues(ctx, args.goal_id)
        case ("show", _):
            return service.show(ctx, args.goal_id)
        case ("ready", _):
            return service.ready(ctx)
        case ("next", _):
            return service.next_candidates(ctx)
        case ("log", "add"):
            return service.add_log(ctx, args.goal_id, args.log_type, args.message, args.data)
        case ("log", "list"):
            return service.list_logs(ctx, args.goal_id, args.event_type, args.limit)
        case ("blockers", _):
            return service.list_blockers(ctx, args.goal_id)
        case ("brief", _):
            return service.brief(ctx)
    raise GGError("USAGE", f"未知の command: {args.command}")


def _issue_ref(text: str) -> domain.IssueRef:
    """host を省略した参照は GH_HOST の host とみなす。GH_HOST が無ければ USAGE（推測しない）。"""
    return domain.parse_issue_ref(text, os.environ.get("GH_HOST") or None)


def _ensure_utf8(args: argparse.Namespace) -> None:
    """UTF-8 にできない引数（surrogateescape された不正なバイト列）を USAGE にする。"""
    for name, value in vars(args).items():
        if isinstance(value, str):
            try:
                value.encode("utf-8")
            except UnicodeEncodeError:
                raise GGError("USAGE", f"--{name} が UTF-8 として扱えない") from None


def _options(conninfo: str) -> str:
    """接続文字列または PGOPTIONS の options に statement_timeout を足す（上書きしない）。"""
    existing = conninfo_to_dict(conninfo).get("options") or os.environ.get("PGOPTIONS", "")
    return f"{existing} -c statement_timeout={STATEMENT_TIMEOUT_MS}".strip()


def _resolve_connection(database: str | None) -> str:
    """接続先を決め、プロセスの環境変数に反映する（docs/contract.md の「接続先」節）。"""
    tool_root = os.environ.get("GG_TOOL_ROOT")
    resolved = connection.resolve(database, Path(tool_root) if tool_root else None, os.environ)
    connection.apply(resolved, os.environ)
    if resolved.warning:
        print(resolved.warning, file=sys.stderr)
    return resolved.conninfo


def run(argv: Sequence[str], conninfo: str = "") -> tuple[int, dict[str, Any]]:
    """argv を実行し (exit code, JSON object) を返す。

    conninfo が空なら、.goalgraph.toml の database と GG_TOOL_ROOT の env ファイルから接続先を決める
    （テストは conninfo を直接渡す）。
    `--help` と `--version` は argparse がテキストを出して SystemExit(0) を送出する
    （contract の JSON 出力の例外）。
    """
    try:
        args = _build_parser().parse_args(list(argv))
        _ensure_utf8(args)
        if getattr(args, "github", None) is not None:  # DB に接続する前に USAGE を返す
            args.issue_ref = _issue_ref(args.github)
        project = config.resolve_project(args.project)
        if not conninfo:
            conninfo = _resolve_connection(project.database)
        actor = config.resolve_actor(args.actor)
        try:
            conn = psycopg.connect(conninfo, options=_options(conninfo))
        except psycopg.OperationalError as e:
            raise GGError("DB_UNAVAILABLE", f"DB に接続できない: {e}") from e
        if (args.command, getattr(args, "action", None)) in READ_ONLY_COMMANDS:
            conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
            conn.read_only = True
        else:
            # lock 後の文が先行 transaction の commit を読むために必須（DB の既定値に依存しない）
            conn.isolation_level = psycopg.IsolationLevel.READ_COMMITTED
        with conn:  # 正常終了で commit、例外で rollback
            ctx = service.Context(conn, project.project_id, actor, project.github_owners)
            result = _dispatch(ctx, args)
        # snapshot を開いたまま gh を待たない
        if (args.command, getattr(args, "action", None)) == ("issue", "list") and not args.no_fetch:
            service.attach_github(result["links"], project.github_owners)
        if args.command == "next":
            service.rank_next(
                result, fetch=not args.no_fetch, limit=args.limit, owners=project.github_owners
            )
        return 0, result
    except GGError as e:
        return (2 if e.code == "USAGE" else 1), e.to_json()
    except pg_errors.UndefinedTable as e:
        return 1, GGError("DB_UNAVAILABLE", f"schema が適用されていない: {e}").to_json()
    except psycopg.Error as e:
        return 1, GGError("DB_ERROR", str(e).strip(), sqlstate=e.sqlstate).to_json()
    except Exception as e:  # 契約上、失敗も必ず JSON で返す
        return 1, GGError("INTERNAL", f"{type(e).__name__}: {e}").to_json()


def main(argv: Sequence[str] | None = None) -> int:
    code, output = run(sys.argv[1:] if argv is None else argv)
    print(json.dumps(output, ensure_ascii=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
