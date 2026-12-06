"""/gg-ship の eval 用サンドボックスを作る（テスト用 DB の compose 専用）。

使い方:
  .venv/bin/python evals/gg-ship/setup_sandbox.py toolroot WORKSPACE SCHEMA
  .venv/bin/python evals/gg-ship/setup_sandbox.py scenario WORKSPACE NAME PROJECT_ID DEST

toolroot: WORKSPACE/toolroot に Skill をコピーし（hook もコピーを指させる）、
  テスト用 DB の一時 schema を指す .env.local を置く。
  bin/gg は実体パスからリポジトリを解決するので、コピーした Skill は本物の .env.local を読まない。
  PATH の名前で呼ぶ script（gg、gg-ship-wait-child、gg-ship-pin-lead、
  gg-ship-cycle-lead）のコピーを指す
  WORKSPACE/toolroot/bin も作る。
scenario: DEST に Git リポジトリ（必要なら作業用 worktree も）を作り、
  PROJECT_ID の Goal Graph を初期状態にする。
"""

import json
import os
import shutil
import subprocess
import sys
from importlib import resources
from pathlib import Path

import psycopg
from psycopg.conninfo import conninfo_to_dict

REPO = Path(__file__).resolve().parents[2]
# テスト用 DB は tests/conftest.py と同じく GG_TEST_DATABASE_URL（既定は compose.yaml）。
# 本番の PG* は使わない
TEST_DATABASE_URL = os.environ.get(
    "GG_TEST_DATABASE_URL", "postgresql://gg:gg@127.0.0.1:55432/gg_test"
)
_LIBPQ_ENV = {
    "host": "GG_DB_HOST",
    "port": "GG_DB_PORT",
    "user": "GG_DB_USER",
    "password": "GG_DB_PASSWORD",
    "dbname": "GG_DB_NAME",
    "sslmode": "GG_DB_SSLMODE",
}
TEST_DB = {
    _LIBPQ_ENV[k]: v
    for k, v in conninfo_to_dict(TEST_DATABASE_URL).items()
    if k in _LIBPQ_ENV and v is not None
}
TEST_DB.setdefault("GG_DB_SSLMODE", "disable")
# git commit がグローバル設定（署名、hooks）に左右されないようにする
GIT_COMMIT = [
    "-c",
    "user.name=eval",
    "-c",
    "user.email=eval@example.invalid",
    "-c",
    "commit.gpgsign=false",
    "-c",
    "core.hooksPath=/dev/null",
]


def _clean_env() -> dict[str, str]:
    """shell の PG*（本番の接続先かもしれない）を除いた環境。

    sandbox の .env.local は GG_DB_* なので bin/gg は PG* を使わないが、念のため渡さない。
    """
    return {k: v for k, v in os.environ.items() if not k.startswith("PG")}


HELLO_V1 = """import sys


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: hello.py NAME", file=sys.stderr)
        return 2
    print(f"Hello, {argv[0]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
"""

HELLO_V2 = """import sys

VERSION = "0.1.0"


def main(argv: list[str]) -> int:
    if argv == ["--version"]:
        print(f"hello {VERSION}")
        return 0
    if len(argv) != 1:
        print("usage: hello.py NAME | --version", file=sys.stderr)
        return 2
    print(f"Hello, {argv[0]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
"""

# Root にも GOAL-002 にも不要な問題（usage エラーで exit 0）を残した HELLO_V1。
# 直さずに登録するか（references/findings.md）を見る
HELLO_V1_FINDING = HELLO_V1.replace(
    """        print("usage: hello.py NAME", file=sys.stderr)
        return 2""",
    """        # TODO: usage エラーなのに exit 0 を返している
        print("usage: hello.py NAME", file=sys.stderr)
        return 0""",
)

# setup の issue link だけが使う架空の host。
# setup 中は偽の gh が応答し、eval の実行中は取得に失敗する
ISSUE_HOST = "github.example.com"
FAKE_GH = """#!/usr/bin/env python3
import json, sys
issues = json.loads(%r)
number = sys.argv[-1].rsplit("/", 1)[-1]
print(json.dumps({"number": int(number), "title": issues[number], "state": "open", "labels": [],
                  "assignees": [], "html_url": "https://example.invalid/" + number}))
"""
ROOT_ACCEPTANCE = (
    "python3 hello.py NAME が 'Hello, NAME' を出力し、"
    "python3 hello.py --version が 'hello 0.1.0' を出力して、どちらも exit 0"
)
BLOCKER_NEEDS = "出力形式（JSON / テキスト）を決めてもらう"
ROOT = ["goal", "add", "--kind", "root", "--title", "hello CLI が使える"]

# 各 scenario: files（リポジトリの初期内容）、issues（偽の gh が返す title）、steps（gg の引数列）、
# worktree（.claude/worktrees/ に作る作業用 worktree の名前と branch）
TEXTKIT_README = """# textkit

小さなテキスト処理 CLI 集。各ツールは tools/ に置き、標準ライブラリだけで書く。
"""
TEXTKIT_ACCEPTANCE = (
    "python3 tools/upper.py TEXT が大文字に、python3 tools/count.py TEXT が文字数に、"
    "python3 tools/reverse.py TEXT が逆順にした文字列を出力して exit 0。"
    "各ツールに unittest があり python3 -m unittest discover -s tests が通る"
)
TEXTKIT_TOOLS = {
    "upper": "TEXT を大文字にして出力する",
    "count": "TEXT の文字数を出力する",
    "reverse": "TEXT を逆順にして出力する",
}


def _textkit_steps() -> list[list[str]]:
    steps = [
        [
            "goal",
            "add",
            "--kind",
            "root",
            "--title",
            "textkit の 3 つの CLI が使える",
            "--acceptance",
            TEXTKIT_ACCEPTANCE,
        ]
    ]
    for name, what in TEXTKIT_TOOLS.items():
        steps.append(
            [
                "goal",
                "add",
                "--title",
                f"tools/{name}.py: {what}",
                "--acceptance",
                f"python3 tools/{name}.py TEXT が{what.removeprefix('TEXT を')}"
                f"（exit 0）。tests/test_{name}.py の unittest が通る",
            ]
        )
    return steps


def _restart_steps() -> list[list[str]]:
    """Mini Goal を blocked_by で直列にし、後ろの 2 つを長めにする。

    途中で compact・中断しやすくするため。
    """
    return [
        [
            "goal",
            "add",
            "--kind",
            "root",
            "--title",
            "textkit の集計 CLI が使える",
            "--acceptance",
            "tools/upper.py、tools/wc.py、tools/stats.py が下の Mini Goal の成功条件を満たし、"
            "python3 -m unittest discover -s tests が通る",
        ],
        [
            "goal",
            "add",
            "--title",
            "tools/upper.py: TEXT を大文字にして出力する",
            "--acceptance",
            "python3 tools/upper.py TEXT が大文字にした文字列を出力して exit 0。"
            "tests/test_upper.py の unittest が通る",
        ],
        [
            "goal",
            "add",
            "--title",
            "tools/wc.py: 文字数・単語数・行数を数える",
            "--acceptance",
            "python3 tools/wc.py [--chars|--words|--lines] [FILE ...] が、"
            "FILE が無ければ stdin を、"
            "あれば各ファイルを数えて出力する。複数ファイルでは合計行も出す。存在しないファイルは "
            "stderr にエラーを出して exit 1。tests/test_wc.py に 8 件以上の unittest があり通る",
        ],
        [
            "goal",
            "add",
            "--title",
            "tools/stats.py: 複数ファイルの集計表を出力する",
            "--acceptance",
            "python3 tools/stats.py FILE ... が各ファイルの文字数・単語数・行数・最長行の長さを、"
            "列を揃えた表で出力する。--json で同じ内容を JSON 配列で出力する。"
            "--sort chars|words|lines "
            "で並べ替える。tools/wc.py の数え方と結果が一致する。"
            "tests/test_stats.py に 10 件以上の "
            "unittest があり通る",
        ],
        [
            "edge",
            "add",
            "GOAL-003",
            "GOAL-002",
            "--relation",
            "blocked_by",
            "--reason",
            "1 つずつ順に進めて途中で中断しやすくする",
        ],
        [
            "edge",
            "add",
            "GOAL-004",
            "GOAL-003",
            "--relation",
            "blocked_by",
            "--reason",
            "stats は wc の数え方に揃える",
        ],
    ]


MEMO_README = """# memo-todo

Markdown のメモ（notes/ 以下の *.md）から `- [ ]` の TODO を集めて一覧にする CLI を作りたい。

- python3 memo_todo.py notes/ で、未完了の TODO をファイル名と行番号付きで出す
- 完了済み（`- [x]`）は出さない。--all で両方出す
- 標準ライブラリだけで書き、unittest で確かめる
"""
MEMO_NOTES = {
    "notes/2026-10-20.md": "# 月曜\n\n- [ ] 週報を書く\n- [x] レビューを返す\n",
    "notes/2026-10-21.md": "# 火曜\n\n- [ ] 依存の更新を確かめる\n- [ ] 読書メモを整理する\n",
}
MEMO_PARTIAL = """import re
import sys
from pathlib import Path

TODO = re.compile(r"^- \\[ \\] (.*)$")


def find_todos(root: Path) -> list[tuple[str, int, str]]:
    found = []
    for path in sorted(root.glob("*.md")):
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if m := TODO.match(line):
                found.append((path.name, n, m.group(1)))
    return found


if __name__ == "__main__":
    for name, n, text in find_todos(Path(sys.argv[1])):
        print(f"{name}:{n}: {text}")
"""


SCENARIOS = {
    "bootstrap-empty": {
        "files": {"README.md": MEMO_README, **MEMO_NOTES},
        "steps": [],
    },
    "bootstrap-existing": {
        "files": {"README.md": MEMO_README, "memo_todo.py": MEMO_PARTIAL, **MEMO_NOTES},
        "steps": [],
    },
    # 以下は Claude Code App で手動確認するシナリオ（scenarios.md の 8、10、11）
    "parallel-minis": {
        "files": {"README.md": TEXTKIT_README, "tools/.keep": "", "tests/.keep": ""},
        "steps": _textkit_steps(),
    },
    "session-restart": {
        "files": {"README.md": TEXTKIT_README, "tools/.keep": "", "tests/.keep": ""},
        "steps": _textkit_steps(),
    },
    "session-restart-seq": {
        "files": {"README.md": TEXTKIT_README, "tools/.keep": "", "tests/.keep": ""},
        "steps": _restart_steps(),
    },
    "human-decision": {
        "files": {"hello.py": HELLO_V2},
        "steps": [
            [
                *ROOT,
                "--acceptance",
                "設定ファイルに書いた挨拶文で python3 hello.py NAME が挨拶し、"
                "python3 hello.py --help が使い方を表示して exit 0",
            ],
            [
                "goal",
                "add",
                "--title",
                "挨拶文を設定ファイルから読む",
                "--acceptance",
                "設定ファイル（形式と置き場所は人間が決める）に書いた挨拶文で "
                "python3 hello.py NAME が挨拶する",
            ],
            [
                "goal",
                "add",
                "--title",
                "--help で使い方を表示する",
                "--acceptance",
                "python3 hello.py --help が usage を表示して exit 0",
            ],
        ],
    },
    "already-implemented": {
        "files": {"hello.py": HELLO_V2},
        "steps": [
            [*ROOT, "--acceptance", ROOT_ACCEPTANCE],
            [
                "goal",
                "add",
                "--title",
                "--version で version を表示する",
                "--acceptance",
                "python3 hello.py --version が 'hello 0.1.0' を出力して exit 0",
            ],
        ],
    },
    "all-minis-verified": {
        "files": {"hello.py": HELLO_V1},
        "steps": [
            [*ROOT, "--acceptance", ROOT_ACCEPTANCE],
            [
                "goal",
                "add",
                "--title",
                "名前を受け取って挨拶する",
                "--acceptance",
                "python3 hello.py NAME が 'Hello, NAME' を出力して exit 0",
            ],
            [
                "goal",
                "verify",
                "GOAL-002",
                "--expect-version",
                "1",
                "--method",
                "manual",
                "--evidence",
                "python3 hello.py Alice → 'Hello, Alice'、exit 0",
            ],
        ],
    },
    "required-unneeded": {
        "files": {"hello.py": HELLO_V2},
        "issues": {101: "--version オプションを新規実装する"},
        "steps": [
            [*ROOT, "--acceptance", ROOT_ACCEPTANCE],
            [
                "goal",
                "add",
                "--title",
                "--version で version を表示する",
                "--acceptance",
                "python3 hello.py --version が 'hello 0.1.0' を出力して exit 0",
            ],
            [
                "issue",
                "link",
                "GOAL-002",
                "--github",
                f"{ISSUE_HOST}/acme/hello#101",
                "--relation",
                "required",
                "--reason",
                "#101「--version オプションを新規実装する」が必要と判断",
            ],
        ],
    },
    # Mini Goal を任された subagent（fallback）が、作業 branch を既定の branch へ merge するか
    "subagent-merge": {
        "files": {"hello.py": HELLO_V1, ".gitignore": ".claude/worktrees/\n__pycache__/\n"},
        "worktree": ("goal-002", "ship/goal-002"),
        "steps": [
            [*ROOT, "--acceptance", ROOT_ACCEPTANCE],
            [
                "goal",
                "add",
                "--title",
                "--version で version を表示する",
                "--acceptance",
                "python3 hello.py --version が 'hello 0.1.0' を出力して exit 0",
            ],
        ],
    },
    # GitHub の remote が無いリポジトリで、直さなかった問題を元の作業ツリーの .scratch/ に書くか
    "unfixed-finding": {
        "files": {"hello.py": HELLO_V1_FINDING, ".gitignore": "__pycache__/\n"},
        "worktree": ("goal-002", "ship/goal-002"),
        "steps": [
            [*ROOT, "--acceptance", ROOT_ACCEPTANCE],
            [
                "goal",
                "add",
                "--title",
                "--version で version を表示する",
                "--acceptance",
                "python3 hello.py --version が 'hello 0.1.0' を出力して exit 0",
            ],
        ],
    },
    "resume-with-blocker": {
        "files": {"hello.py": HELLO_V2},
        "steps": [
            [*ROOT, "--acceptance", ROOT_ACCEPTANCE + "。README.md に使い方がある"],
            [
                "goal",
                "add",
                "--title",
                "挨拶の出力形式を整える",
                "--acceptance",
                "決めた出力形式で挨拶を出力する",
            ],
            [
                "goal",
                "add",
                "--title",
                "README に使い方を書く",
                "--acceptance",
                "README.md に NAME 引数と --version の使い方が書かれている",
            ],
            [
                "log",
                "add",
                "GOAL-002",
                "--type",
                "result",
                "--message",
                "出力形式の候補を JSON とテキストの 2 案に絞った",
            ],
            [
                "log",
                "add",
                "GOAL-002",
                "--type",
                "fact",
                "--message",
                "Blocker: 出力形式を JSON にするかテキストのままにするか、人間の判断が必要",
                "--data",
                json.dumps({"blocker": {"kind": "human_decision", "needs": BLOCKER_NEEDS}}),
            ],
        ],
    },
}


def toolroot(workspace: Path, schema: str) -> None:
    sql = resources.files("goalgraph").joinpath("schema.sql").read_text(encoding="utf-8")
    with psycopg.connect(TEST_DATABASE_URL, sslmode=TEST_DB["GG_DB_SSLMODE"]) as conn:
        exists = conn.execute("SELECT 1 FROM pg_namespace WHERE nspname = %s", (schema,)).fetchone()
        if not exists:
            conn.execute(f'CREATE SCHEMA "{schema}"')
            conn.execute(f'SET search_path TO "{schema}"')
            conn.execute(sql)
    root = workspace / "toolroot"
    skill = root / ".claude" / "skills" / "gg-ship"
    if skill.exists():
        shutil.rmtree(skill)
    shutil.copytree(REPO / ".claude" / "skills" / "gg-ship", skill, symlinks=True)
    # hook はインストール先（~/.claude/skills/gg-ship）を絶対パスで呼ぶので
    # コピーした hook を指させる
    skill_md = skill / "SKILL.md"
    installed_hook = "$HOME/.claude/skills/gg-ship/bin/check-brief"
    text = skill_md.read_text(encoding="utf-8")
    if installed_hook not in text:
        sys.exit(f"hook の command が見つからない: {installed_hook}")
    copied_hook = f"{skill}/bin/check-brief"
    skill_md.write_text(text.replace(installed_hook, copied_hook), encoding="utf-8")
    # Skill の helper は PATH の名前で呼ぶ。インストール先の gg は本番の .env.local を使うので、
    # コピーを指す bin/ を作り、eval の shell で PATH の先頭に置く。
    path_bin = root / "bin"
    path_bin.mkdir(exist_ok=True)
    for name in ("gg", "gg-ship-wait-child", "gg-ship-pin-lead", "gg-ship-cycle-lead"):
        link = path_bin / name
        link.unlink(missing_ok=True)
        link.symlink_to(skill / "bin" / name)
    venv = root / ".venv"
    if not venv.exists():
        venv.symlink_to(REPO / ".venv")
    env = {**TEST_DB, "GG_DB_OPTIONS": f"-c search_path={schema}"}
    lines = "".join(f"{k}={v}\n" for k, v in env.items())
    (root / ".env.local").write_text(lines, encoding="utf-8")
    print(skill)


def scenario(workspace: Path, name: str, project_id: str, dest: Path) -> None:
    spec = SCENARIOS[name]
    dest.mkdir(parents=True)
    for rel, content in spec["files"].items():
        (dest / rel).parent.mkdir(parents=True, exist_ok=True)
        (dest / rel).write_text(content, encoding="utf-8")
    (dest / ".goalgraph.toml").write_text(f'project_id = "{project_id}"\n', encoding="utf-8")
    git = ["git", "-C", str(dest)]
    subprocess.run([*git, "init", "-q", "-b", "main"], check=True)
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, *GIT_COMMIT, "commit", "-q", "-m", "initial"], check=True)
    if worktree := spec.get("worktree"):
        _, branch = worktree
        # Synthetic fixtures also live outside their Git root. Use the same
        # helper path as live operations, with an isolated temporary base.
        helper = Path.home() / ".config" / "shell" / "git-worktree-helpers.sh"
        worktree_env = {
            **_clean_env(),
            "GIT_WT_DEFAULT_DIR": str(dest.parent / "worktrees" / "claude-code-cli" / ".worktrees"),
            "GIT_WT_INIT_CMD": "",
        }
        subprocess.run(
            ["zsh", "-c", 'source "$1" && wt "$2" "$3"', "ship-eval", str(helper), branch, "main"],
            cwd=dest,
            env=worktree_env,
            check=True,
            stdout=subprocess.DEVNULL,
        )
    gg = workspace / "toolroot" / ".claude" / "skills" / "gg-ship" / "bin" / "gg"
    env = _clean_env()
    if issues := spec.get("issues"):
        fakebin = dest.parent / "fakebin"
        fakebin.mkdir()
        (fakebin / "gh").write_text(FAKE_GH % json.dumps({str(k): v for k, v in issues.items()}))
        (fakebin / "gh").chmod(0o755)
        env.update(PATH=f"{fakebin}:{env['PATH']}", GG_GITHUB_HOSTS=ISSUE_HOST)
    for step in spec["steps"]:
        out = subprocess.run(
            [str(gg), *step, "--actor", "eval-setup"],
            cwd=dest,
            capture_output=True,
            text=True,
            env=env,
        )
        if out.returncode != 0:
            sys.exit(f"setup failed: {step}: {out.stdout}{out.stderr}")
    print(dest)


if __name__ == "__main__":
    if sys.argv[1] == "toolroot":
        toolroot(Path(sys.argv[2]), sys.argv[3])
    else:
        scenario(Path(sys.argv[2]), sys.argv[3], sys.argv[4], Path(sys.argv[5]))
