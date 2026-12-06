"""子 Session を待つ script の振る舞い。

対象は .claude/skills/gg-ship/bin/gg-ship-wait-child。旗振り役はこれを background で動かし、
result が記録されたか、子 Session が入力待ち（blocked）になったか、子 Session が消えたときに起きる。
herdr と gg は偽物に差し替える（herdr は PATH の先頭、gg は script と同じ directory に置く）。
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

SKILL = Path(__file__).resolve().parents[1] / ".claude" / "skills" / "gg-ship"
SCRIPT = SKILL / "bin" / "gg-ship-wait-child"

# 呼ばれるたびに、sequence の次の要素を返す（最後の要素は繰り返す）
FAKE = """#!{python}
import json, sys
from pathlib import Path
state = Path({state!r})
calls = json.loads(state.read_text())
seq = calls["seq"]
out = seq[min(calls["n"], len(seq) - 1)]
calls["n"] += 1
calls["argv"].append(sys.argv[1:])
state.write_text(json.dumps(calls))
if out.get("exit", 0):
    sys.stderr.write(json.dumps(out["stderr"]))
    sys.exit(out["exit"])
print(json.dumps(out["stdout"]))
"""


def _fake(path: Path, state: Path, seq: list[dict[str, Any]]) -> None:
    state.write_text(json.dumps({"seq": seq, "n": 0, "argv": []}))
    path.write_text(FAKE.format(python=sys.executable, state=str(state)))
    path.chmod(0o755)


def _agent(status: str) -> dict[str, Any]:
    return {"stdout": {"id": "cli:agent:get", "result": {"agent": {"agent_status": status}}}}


def _results(*events: tuple[int, str]) -> dict[str, Any]:
    return {
        "stdout": {
            "events": [
                {"id": i, "payload": {"data": {"ship": {"outcome": outcome}}}}
                for i, outcome in events
            ]
        }
    }


def _run(
    tmp_path: Path,
    herdr: list[dict[str, Any]],
    gg: list[dict[str, Any]],
    options: tuple[str, ...] = ("--interval", "0"),
) -> tuple[subprocess.CompletedProcess[str], dict[str, Any], dict[str, Any]]:
    bindir = tmp_path / "skill-bin"
    pathdir = tmp_path / "path"
    bindir.mkdir()
    pathdir.mkdir()
    shutil.copy(SCRIPT, bindir / "gg-ship-wait-child")
    _fake(bindir / "gg", tmp_path / "gg.json", gg)
    _fake(pathdir / "herdr", tmp_path / "herdr.json", herdr)
    out = subprocess.run(
        [sys.executable, str(bindir / "gg-ship-wait-child"), "GOAL-012", "goal-012", *options],
        env={**os.environ, "PATH": f"{pathdir}{os.pathsep}{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        timeout=20,
    )
    herdr_calls = json.loads((tmp_path / "herdr.json").read_text())
    gg_calls = json.loads((tmp_path / "gg.json").read_text())
    return out, herdr_calls, gg_calls


def test_returns_when_a_new_result_is_recorded_and_ignores_idle(tmp_path: Path) -> None:
    # 子 Session は自分の subagent を待つ間も idle になる。idle では戻らず、新しい result で戻る
    out, herdr, gg = _run(
        tmp_path,
        herdr=[_agent("working"), _agent("idle"), _agent("working"), _agent("idle")],
        gg=[_results(), _results(), _results(), _results((7, "verified"))],
    )

    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == {
        "event": "result",
        "goal_id": "GOAL-012",
        "result_event_id": 7,
        "outcome": "verified",
    }
    assert gg["argv"][0] == ["log", "list", "GOAL-012", "--type", "result"]
    assert herdr["argv"][0] == ["agent", "get", "goal-012"]


def test_result_recorded_before_start_is_not_counted(tmp_path: Path) -> None:
    # 前の周の result（rebase 前の記録など）では戻らない
    out, _, _ = _run(
        tmp_path,
        herdr=[_agent("working")],
        gg=[
            _results((5, "blocked")),
            _results((5, "blocked")),
            _results((9, "verified"), (5, "blocked")),
        ],
    )

    assert json.loads(out.stdout)["result_event_id"] == 9


def test_returns_when_the_child_becomes_blocked(tmp_path: Path) -> None:
    out, _, _ = _run(
        tmp_path,
        herdr=[_agent("working"), _agent("idle"), _agent("blocked")],
        gg=[_results()],
    )

    assert out.returncode == 0, out.stderr
    expected = {"event": "blocked", "goal_id": "GOAL-012", "agent": "goal-012"}
    assert json.loads(out.stdout) == expected


def test_started_while_blocked_waits_until_blocked_again(tmp_path: Path) -> None:
    # 入力待ちを伝えたあとに張り直したとき、同じ入力待ちですぐに戻らない
    out, herdr, _ = _run(
        tmp_path,
        herdr=[_agent("blocked"), _agent("blocked"), _agent("working"), _agent("blocked")],
        gg=[_results()],
    )

    assert json.loads(out.stdout)["event"] == "blocked"
    assert herdr["n"] == 4


def test_returns_when_the_child_agent_is_gone(tmp_path: Path) -> None:
    gone = {
        "exit": 1,
        "stderr": {"error": {"code": "agent_not_found", "message": "agent goal-012 not found"}},
    }
    out, _, _ = _run(tmp_path, herdr=[_agent("working"), gone], gg=[_results()])

    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == {"event": "gone", "goal_id": "GOAL-012", "agent": "goal-012"}


def test_returns_stalled_when_idle_continues_without_result(tmp_path: Path) -> None:
    # 文章で質問して turn を終えた、result を書き忘れたなど、idle のまま止まった子 Session に気づく
    out, _, _ = _run(
        tmp_path,
        herdr=[_agent("working"), _agent("idle")],
        gg=[_results()],
        options=("--interval", "0.05", "--stall-after", "0.3"),
    )

    assert out.returncode == 0, out.stderr
    stalled = json.loads(out.stdout)
    assert stalled["event"] == "stalled"
    assert stalled["goal_id"] == "GOAL-012"
    assert stalled["agent"] == "goal-012"
    assert stalled["idle_seconds"] >= 0.3


def test_short_idles_between_working_do_not_count_as_stalled(tmp_path: Path) -> None:
    # subagent が終わってから子 Session が動き出すまでの短い idle は、続けて数えない
    flapping = [_agent("idle"), _agent("working")] * 10
    out, _, _ = _run(
        tmp_path,
        herdr=flapping,
        gg=[_results()] * 21 + [_results((3, "verified"))],
        options=("--interval", "0.05", "--stall-after", "0.3"),
    )

    assert json.loads(out.stdout)["event"] == "result"


def test_called_through_path_symlink_uses_gg_next_to_the_real_script(tmp_path: Path) -> None:
    # Skill は ~/.local/bin の symlink（PATH の名前）で呼ぶ。symlink ではなく実体の隣の gg を使う
    bindir = tmp_path / "skill-bin"
    pathdir = tmp_path / "path"
    bindir.mkdir()
    pathdir.mkdir()
    shutil.copy(SCRIPT, bindir / "gg-ship-wait-child")
    (bindir / "gg-ship-wait-child").chmod(0o755)
    (pathdir / "gg-ship-wait-child").symlink_to(bindir / "gg-ship-wait-child")
    _fake(bindir / "gg", tmp_path / "gg.json", [_results(), _results((4, "verified"))])
    _fake(pathdir / "herdr", tmp_path / "herdr.json", [_agent("working")])
    out = subprocess.run(
        ["gg-ship-wait-child", "GOAL-012", "goal-012", "--interval", "0"],
        env={**os.environ, "PATH": f"{pathdir}{os.pathsep}{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        timeout=20,
    )

    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout)["result_event_id"] == 4


@pytest.mark.parametrize(
    "payload",
    [
        {"data": {"task": {"status": "COMPLETE"}}},
        {"data": {"ship": {"outcome": "COMPLETE"}}},
        {"data": {"ship": {"outcome": "unknown"}}},
        {"data": {"ship": {"outcome": None}}},
        {"data": {"ship": {"outcome": ["verified"]}}},
        {"data": {"ship": ["verified"]}},
        {"data": ["verified"]},
        ["verified"],
    ],
)
def test_ignores_partial_unknown_and_malformed_results_until_final(
    tmp_path: Path, payload: Any
) -> None:
    invalid = {"stdout": {"events": [{"id": 6, "payload": payload}]}}
    out, herdr, gg = _run(
        tmp_path,
        herdr=[_agent("working")],
        gg=[_results(), invalid, _results((9, "verified"))],
    )
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout)["result_event_id"] == 9
    assert json.loads(out.stdout)["outcome"] == "verified"
    assert herdr["n"] == 1
    assert gg["n"] == 3


@pytest.mark.parametrize("final", ["verified", "blocked", "failed"])
def test_explicit_assignment_anchor_accepts_final_already_present_at_launch(
    tmp_path: Path, final: str
) -> None:
    out, herdr, gg = _run(
        tmp_path,
        herdr=[_agent("working"), _agent("blocked")],
        gg=[_results((2, "failed"), (5, "blocked"), (9, final))],
        options=("--interval", "0", "--after-event-id", "5"),
    )
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == {
        "event": "result",
        "goal_id": "GOAL-012",
        "result_event_id": 9,
        "outcome": final,
    }
    assert herdr["n"] == 0
    assert gg["n"] == 1  # no extra snapshot that could skip the current assignment


def test_selects_latest_valid_final_even_when_higher_partial_exists(tmp_path: Path) -> None:
    out, _, _ = _run(
        tmp_path,
        herdr=[_agent("working"), _agent("blocked")],
        gg=[_results(), _results((7, "verified"), (9, "COMPLETE"), (6, "failed"))],
    )
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout)["result_event_id"] == 7
    assert json.loads(out.stdout)["outcome"] == "verified"


def test_rearming_keeps_original_assignment_anchor_and_ignores_old_attempts(tmp_path: Path) -> None:
    first = tmp_path / "first"
    first.mkdir()
    out, _, _ = _run(
        first,
        herdr=[_agent("working"), _agent("blocked")],
        gg=[_results((2, "failed"), (5, "blocked"))],
        options=("--interval", "0", "--after-event-id", "5"),
    )
    assert json.loads(out.stdout)["event"] == "blocked"
    resumed = tmp_path / "resumed"
    resumed.mkdir()
    out, _, gg = _run(
        resumed,
        herdr=[_agent("blocked"), _agent("working"), _agent("blocked")],
        gg=[_results((2, "failed"), (5, "blocked"), (8, "verified"))],
        options=("--interval", "0", "--after-event-id", "5"),
    )
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout)["result_event_id"] == 8
    assert gg["n"] == 1


def test_negative_assignment_anchor_rejected_before_tools(tmp_path: Path) -> None:
    out, herdr, gg = _run(
        tmp_path,
        herdr=[_agent("working")],
        gg=[_results()],
        options=("--after-event-id", "-1"),
    )
    assert out.returncode == 2
    assert "nonnegative" in out.stderr
    assert herdr["n"] == gg["n"] == 0
