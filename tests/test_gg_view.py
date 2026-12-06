"""Goal Graph の状態を表で出す script の振る舞い。

対象は .claude/skills/gg-view/bin/gg-view。`gg brief` の JSON を読み、
Root の見出しと Mini Goal の表を stdout に出す。gg は偽物に差し替える
（script はリポジトリ内の .claude/skills/gg-ship/bin/gg を実体パスから解決するので、
同じ配置を一時 directory に作る）。
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

SCRIPT = Path(__file__).resolve().parents[1] / ".claude" / "skills" / "gg-view" / "bin" / "gg-view"

FAKE_GG = """#!{python}
import json, sys
from pathlib import Path
Path({argv!r}).write_text(json.dumps(sys.argv[1:]))
out = json.loads(Path({out!r}).read_text())
print(json.dumps(out["stdout"], ensure_ascii=False))
sys.exit(out["exit"])
"""


def _goal(gid: str, kind: str, title: str, status: str, priority: str) -> dict[str, Any]:
    return {
        "id": gid,
        "kind": kind,
        "title": title,
        "status": status,
        "priority": priority,
        "version": 1,
    }


def _brief(**override: Any) -> dict[str, Any]:
    root = _goal("GOAL-001", "root", "メモアプリを公開する", "open", "P1")
    goals = [
        root,
        _goal("GOAL-002", "mini", "DB schema を作る", "verified", "P1"),
        _goal("GOAL-003", "mini", "一覧画面を作る", "open", "P1"),
        _goal("GOAL-004", "mini", "検索を実装する", "open", "P2"),
        _goal("GOAL-005", "mini", "デプロイ手順を書く", "open", "P2"),
        _goal("GOAL-006", "mini", "旧 UI の移行", "cancelled", "P3"),
        # id は番号の整数順に並べる（GOAL-010 は GOAL-005 の後）
        _goal("GOAL-010", "mini", "README を書く", "verified", "P3"),
    ]
    brief: dict[str, Any] = {
        "project_id": "demo",
        "root": {**root, "description": "", "acceptance_criteria": "公開 URL で開ける"},
        "goals": goals,
        "edges": [
            {"source_id": "GOAL-001", "target_id": "GOAL-002", "relation": "requires"},
            {"source_id": "GOAL-001", "target_id": "GOAL-004", "relation": "requires"},
            {"source_id": "GOAL-001", "target_id": "GOAL-005", "relation": "requires"},
            {"source_id": "GOAL-001", "target_id": "GOAL-010", "relation": "requires"},
            {"source_id": "GOAL-004", "target_id": "GOAL-003", "relation": "requires"},
            {"source_id": "GOAL-005", "target_id": "GOAL-003", "relation": "blocked_by"},
        ],
        "progress": {"open": 3, "verified": 2, "cancelled": 1},
        "root_verifiable": False,
        "ready": [{**goals[2], "blocker_ids": [10], "hints": []}],
        "blockers": [
            {"id": 11, "goal_id": None, "event_type": "fact"},
            {"id": 10, "goal_id": "GOAL-003", "event_type": "fact"},
        ],
        "recent": [],
        "project_hints": [],
    }
    brief.update(override)
    return brief


def _run(
    tmp_path: Path,
    stdout: dict[str, Any],
    *args: str,
    exit_code: int = 0,
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    repo = tmp_path / "repo"
    view_bin = repo / ".claude" / "skills" / "gg-view" / "bin"
    ship_bin = repo / ".claude" / "skills" / "gg-ship" / "bin"
    view_bin.mkdir(parents=True)
    ship_bin.mkdir(parents=True)
    shutil.copy(SCRIPT, view_bin / "gg-view")
    (tmp_path / "out.json").write_text(json.dumps({"stdout": stdout, "exit": exit_code}))
    gg = ship_bin / "gg"
    gg.write_text(
        FAKE_GG.format(
            python=sys.executable, argv=str(tmp_path / "argv.json"), out=str(tmp_path / "out.json")
        )
    )
    gg.chmod(0o755)
    # インストール後と同じく、PATH の symlink から呼ぶ
    pathdir = tmp_path / "path"
    pathdir.mkdir()
    (pathdir / "gg-view").symlink_to(view_bin / "gg-view")
    out = subprocess.run(
        [sys.executable, str(pathdir / "gg-view"), *args],
        env={**os.environ, "PATH": f"{pathdir}{os.pathsep}{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        timeout=20,
    )
    argv_file = tmp_path / "argv.json"
    argv = json.loads(argv_file.read_text()) if argv_file.exists() else []
    return out, argv


def test_root_heading_and_mini_table(tmp_path: Path) -> None:
    out, argv = _run(tmp_path, _brief())

    assert out.returncode == 0, out.stderr
    assert argv == ["brief"]
    assert out.stdout == (
        "ROOT GOAL-001 [open] P1  メモアプリを公開する\n"
        "     mini 2/5 verified, 1 cancelled | root_verifiable: no | blockers: 2\n"
        "\n"
        "ID        STATUS    STATE    PRI  BLK  TITLE\n"
        "GOAL-002  verified  -        P1   0    DB schema を作る\n"
        "GOAL-003  open      ready    P1   1    一覧画面を作る\n"
        "GOAL-004  open      waiting  P2   0    検索を実装する\n"
        "GOAL-005  open      blocked  P2   0    デプロイ手順を書く\n"
        "GOAL-010  verified  -        P3   0    README を書く\n"
    )


def test_all_option_shows_cancelled_rows(tmp_path: Path) -> None:
    out, _ = _run(tmp_path, _brief(), "--all")

    assert out.returncode == 0, out.stderr
    lines = out.stdout.splitlines()
    assert lines[3] == "ID        STATUS     STATE    PRI  BLK  TITLE"
    assert "GOAL-006  cancelled  -        P3   0    旧 UI の移行" in lines


def test_blocked_by_takes_precedence_over_unmet_requires(tmp_path: Path) -> None:
    brief = _brief()
    brief["edges"].append(
        {"source_id": "GOAL-004", "target_id": "GOAL-005", "relation": "blocked_by"}
    )

    out, _ = _run(tmp_path, brief)

    assert "GOAL-004  open      blocked  P2   0    検索を実装する" in out.stdout.splitlines()


def test_root_verifiable_and_verified_root(tmp_path: Path) -> None:
    brief = _brief(root_verifiable=True)
    out, _ = _run(tmp_path, brief)
    assert "root_verifiable: yes" in out.stdout

    root = {**brief["root"], "status": "verified"}
    out, _ = _run(tmp_path / "verified", _brief(root=root, root_verifiable=False))
    assert out.stdout.startswith("ROOT GOAL-001 [verified] P1  メモアプリを公開する\n")


def test_without_root_and_minis(tmp_path: Path) -> None:
    out, _ = _run(
        tmp_path,
        _brief(
            root=None,
            goals=[],
            edges=[],
            progress={"open": 0, "verified": 0, "cancelled": 0},
            ready=[],
            blockers=[],
        ),
    )

    assert out.returncode == 0, out.stderr
    assert out.stdout == (
        "ROOT (none)\n"
        "     mini 0/0 verified, 0 cancelled | root_verifiable: no | blockers: 0\n"
        "\n"
        "(no mini goals)\n"
    )


def test_control_characters_in_title_do_not_break_rows(tmp_path: Path) -> None:
    brief = _brief()
    brief["goals"][2] = {**brief["goals"][2], "title": "一覧\n画面\x1b[31m"}

    out, _ = _run(tmp_path, brief)

    assert "GOAL-003  open      ready    P1   1    一覧 画面 [31m" in out.stdout.splitlines()


def test_gg_error_is_reported_on_stderr_with_same_exit_code(tmp_path: Path) -> None:
    error = {"error": "PROJECT_NOT_CONFIGURED", "message": "Git root に .goalgraph.toml が無い"}

    out, _ = _run(tmp_path, error, exit_code=1)

    assert out.returncode == 1
    assert out.stdout == ""
    assert out.stderr == "gg-view: PROJECT_NOT_CONFIGURED: Git root に .goalgraph.toml が無い\n"
