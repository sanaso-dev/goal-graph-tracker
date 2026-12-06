"""Lead の自動切替を fake herdr の外部 sequence で検証する。"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / ".claude/skills/gg-ship/bin/gg-ship-cycle-lead"
FAKE = """#!{python}
import json, sys
from pathlib import Path
p = Path({state!r})
s = json.loads(p.read_text())
a = sys.argv[1:]
if '--timeout' in a and '--wait' not in a:
    print('error: --timeout requires --wait', file=sys.stderr)
    sys.exit(2)
s['calls'].append(a)
if a[:2] == ['agent', 'get']:
    out = s['agents'][min(s['n'], len(s['agents'])-1)]
    s['n'] += 1
    if s.get('poll_observed') and s['n'] > 1:
        Path(s['poll_observed']).touch()
    if s.get('release') and Path(s['release']).exists():
        out['terminal_id'] = 'released-terminal'
else:
    out = {{'ok': True}}
    if len(a)>3 and a[3] == '/clear' and s.get('clear_fail'):
        p.write_text(json.dumps(s))
        sys.exit(1)
    if len(a)>3 and a[3] != '/clear' and a[3] != '/gg-ship' and s.get('read_fail'):
        p.write_text(json.dumps(s))
        print('secret credential', file=sys.stderr)
        sys.exit(1)
    if len(a)>3 and a[3] not in ('/clear', '/gg-ship') and not s.get('read_denied'):
        for line in a[3].splitlines():
            if line.startswith('READ_RECEIPT='):
                receipt = Path(json.loads(line.split('=', 1)[1]))
                receipt.write_text(s.get('receipt_content', 'loaded'))
p.write_text(json.dumps(s))
print(json.dumps({{'result': {{'agent': out}}}}))
"""


def agent(
    seq: int | None, session: str = "old", status: str = "idle", **extra: Any
) -> dict[str, Any]:
    return {
        "pane_id": "test-pane",
        "terminal_id": "terminal",
        "agent": "claude",
        "agent_session": {"agent": "claude", "kind": "id", "source": "native", "value": session},
        "agent_status": status,
        "interactive_ready": True,
        "completion_seq": seq,
        **extra,
    }


def setup(
    tmp_path: Path, agents: list[dict[str, Any]], **extra: Any
) -> tuple[Path, dict[str, str]]:
    state = tmp_path / "herdr.json"
    state.write_text(json.dumps({"agents": agents, "calls": [], "n": 0, **extra}))
    fake = tmp_path / "herdr"
    fake.write_text(FAKE.format(python=sys.executable, state=str(state)))
    fake.chmod(0o755)
    handoff = tmp_path / 'handoff " $file.md'
    handoff.write_text("handoff")
    env = {
        **os.environ,
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "HERDR_ENV": "1",
        "HERDR_PANE_ID": "test-pane",
        "TMPDIR": str(tmp_path),
    }
    return handoff, env


def run(
    tmp_path: Path, agents: list[dict[str, Any]], **extra: Any
) -> tuple[subprocess.CompletedProcess[str], dict[str, Any], dict[str, Any]]:
    handoff, env = setup(tmp_path, agents, **extra)
    out = subprocess.run(
        [sys.executable, str(SCRIPT), str(handoff), "--run", "--timeout", "2"],
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    calls = json.loads((tmp_path / "herdr.json").read_text())
    status = (
        json.loads(Path(json.loads(out.stdout)["status_path"]).read_text()) if out.stdout else {}
    )
    return out, calls, status


def prompts(state: dict[str, Any]) -> list[list[str]]:
    return [a for a in state["calls"] if a[:2] == ["agent", "prompt"]]


def test_clear_read_ship_in_order_after_new_completed_turn(tmp_path: Path) -> None:
    out, calls, status = run(
        tmp_path, [agent(1, status="working"), agent(1), agent(2), agent(2, "new"), agent(3, "new")]
    )
    assert out.returncode == 0, out.stderr
    sent = prompts(calls)
    assert [a[3] for a in sent][::2] == ["/clear", "/gg-ship"]
    assert json.dumps(str(tmp_path / 'handoff " $file.md'), ensure_ascii=False) in sent[1][3]
    assert "Read" in sent[1][3] and "--wait" in sent[1]
    assert sent[0] == ["agent", "prompt", "test-pane", "/clear"]
    assert "--timeout" in sent[1] and "--wait" in sent[1]
    assert sent[2][4:7] == ["--wait", "--until", "working"]
    assert "--timeout" in sent[2]
    assert all(a[2] == "test-pane" for a in calls["calls"])
    assert status["state"] == "complete"


@pytest.mark.parametrize(
    "agents,expected",
    [
        ([agent(1, status="working"), agent(2, status="blocked")], 0),
        ([agent(1, status="working"), agent(2), agent(2)], 1),
        (
            [
                agent(1, status="working"),
                agent(2),
                agent(2, "new"),
                agent(3, "new", status="blocked"),
            ],
            2,
        ),
        ([agent(1, status="working"), agent(2), agent(2, "new"), agent(3, "other")], 2),
        ([agent(1, agent="codex")], 0),
        ([agent(1, status="working"), agent(2, terminal_id="other")], 0),
        ([agent(1, status="working"), agent(1, status="unknown")], 0),
        ([agent(1, status="working"), agent(1)], 0),
        ([agent(1, status="working"), agent(2, "other")], 0),
        ([agent(1, status="working"), agent(2, launch_pending=True)], 0),
        ([agent(1, status="working"), agent(2), agent(2, "new"), agent(2, "new")], 2),
    ],
)
def test_unsafe_or_unfinished_state_stops_without_retry(
    tmp_path: Path, agents: list[dict[str, Any]], expected: int
) -> None:
    out, calls, status = run(tmp_path, agents)
    assert out.returncode != 0
    assert len(prompts(calls)) == expected
    assert status["state"] == "failed"


def test_read_failure_never_sends_ship_or_records_raw_error(tmp_path: Path) -> None:
    out, calls, status = run(
        tmp_path, [agent(1, status="working"), agent(2), agent(2, "new")], read_fail=True
    )
    assert out.returncode != 0
    assert len(prompts(calls)) == 2
    assert "secret credential" not in json.dumps(status)
    info = json.loads(out.stdout)
    assert "secret credential" not in Path(info["log_path"]).read_text()


@pytest.mark.parametrize("missing", [True, False])
def test_missing_handoff_or_nonherdr_runs_no_commands(tmp_path: Path, missing: bool) -> None:
    handoff, env = setup(tmp_path, [agent(1, status="working")])
    if missing:
        handoff.unlink()
    else:
        env["HERDR_ENV"] = "0"
    out = subprocess.run(
        [sys.executable, str(SCRIPT), str(handoff), "--run"],
        env=env,
        capture_output=True,
        text=True,
        timeout=5,
    )
    assert out.returncode != 0
    assert json.loads((tmp_path / "herdr.json").read_text())["calls"] == []
    status = json.loads(Path(json.loads(out.stdout)["status_path"]).read_text())
    assert status["state"] == "failed"


def test_symlink_detaches_and_reports_persistent_status(tmp_path: Path) -> None:
    handoff, env = setup(
        tmp_path, [agent(1, status="working"), agent(2), agent(2, "new"), agent(3, "new")]
    )
    link = tmp_path / "cycle"
    link.symlink_to(SCRIPT)
    out = subprocess.run(
        [str(link), str(handoff), "--timeout", "2"],
        env=env,
        capture_output=True,
        text=True,
        timeout=5,
    )
    assert out.returncode == 0, out.stderr
    info = json.loads(out.stdout)
    assert isinstance(info["pid"], int)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        status = json.loads(Path(info["status_path"]).read_text())
        if status["state"] in ("complete", "failed"):
            break
        time.sleep(0.02)
    assert status["state"] == "complete"
    assert Path(info["status_path"]).parent.stat().st_mode & 0o777 == 0o700


@pytest.mark.parametrize(
    "first_session,second_session,first_socket,second_socket,contends",
    [
        ("lead-a", "lead-a", "", "", True),
        ("lead-a", "lead-b", "", "", False),
        ("lead-a", "lead-a", "/tmp/herdr-a.sock", "/tmp/herdr-b.sock", False),
        ("lead-a", "lead-b", "/tmp/herdr-a.sock", "/tmp/herdr-a.sock", True),
        ("", "default", "", "", True),
    ],
)
def test_detached_worker_keeps_single_flight_lock(
    tmp_path: Path,
    first_session: str,
    second_session: str,
    first_socket: str,
    second_socket: str,
    contends: bool,
) -> None:
    observed = tmp_path / "poll-observed"
    release = tmp_path / "release-worker"
    handoff, env = setup(
        tmp_path,
        [agent(1, status="working")],
        poll_observed=str(observed),
        release=str(release),
    )
    env.update(HERDR_SESSION=first_session, HERDR_SOCKET_PATH=first_socket)
    other = tmp_path / "other"
    other.mkdir()
    other_handoff, other_env = setup(
        other, [agent(1, status="working"), agent(2), agent(2, "new"), agent(3, "new")]
    )
    other_env.update(
        TMPDIR=str(tmp_path), HERDR_SESSION=second_session, HERDR_SOCKET_PATH=second_socket
    )
    # The sentinel controls lifetime; 60s is only a safety bound, longer than
    # the bounded startup, observation, contention and cleanup operations.
    command = [str(SCRIPT), str(handoff), "--timeout", "60"]
    status_path = None
    try:
        first = subprocess.run(command, env=env, capture_output=True, text=True, timeout=5)
        assert first.returncode == 0, first.stderr
        status_path = Path(json.loads(first.stdout)["status_path"])
        deadline = time.monotonic() + 5
        while not observed.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert observed.exists(), "detached worker did not reach its held poll"
        assert json.loads(status_path.read_text())["state"] == "running"

        second = subprocess.run(
            [str(SCRIPT), str(other_handoff), "--run", "--timeout", "2"],
            env=other_env,
            capture_output=True,
            text=True,
            timeout=5,
        )
        assert second.returncode == (1 if contends else 0), second.stderr
        status = json.loads(Path(json.loads(second.stdout)["status_path"]).read_text())
        if contends:
            assert status == {"state": "failed", "stage": "already_running"}
        else:
            assert status["state"] == "complete"
    finally:
        # Release even if the contention assertion fails. Wait for the worker
        # to stop using fake herdr before pytest removes the fixture directory.
        release.touch()
        if status_path is not None:
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                status = json.loads(status_path.read_text())
                if status["state"] == "failed":
                    break
                time.sleep(0.02)
            assert status == {"state": "failed", "stage": "terminal_changed"}
    assert prompts(json.loads((tmp_path / "herdr.json").read_text())) == []


def test_clear_failure_is_not_retried(tmp_path: Path) -> None:
    out, calls, status = run(tmp_path, [agent(1, status="working"), agent(2)], clear_fail=True)
    assert out.returncode == 1
    assert [a[3] for a in prompts(calls)] == ["/clear"]
    assert status == {"state": "failed", "stage": "herdr_failed"}


@pytest.mark.parametrize("settled", ["idle", "done"])
def test_working_without_completion_sequence_waits_for_current_turn(
    tmp_path: Path, settled: str
) -> None:
    out, calls, status = run(
        tmp_path,
        [
            agent(None, status="working"),
            agent(None, status="unknown"),
            agent(2, status=settled),
            agent(2, "new", status=settled),
            agent(3, "new", status=settled),
        ],
    )
    assert out.returncode == 0, out.stderr
    assert [a[3] for a in prompts(calls)][::2] == ["/clear", "/gg-ship"]
    assert status["state"] == "complete"


@pytest.mark.parametrize("status", ["idle", "done", "unknown"])
def test_only_an_inflight_working_turn_can_arm(tmp_path: Path, status: str) -> None:
    out, calls, result = run(tmp_path, [agent(1, status=status), agent(2)])
    assert out.returncode == 1
    assert result == {"state": "failed", "stage": "not_working"}
    assert prompts(calls) == []


@pytest.mark.parametrize("omit", [True, False])
def test_manual_claude_can_cycle_without_managed_ready_or_completion_fields(
    tmp_path: Path, omit: bool
) -> None:
    states = [
        agent(None, status="working"),
        agent(None, status="idle"),
        agent(1, status="done"),
        agent(None, "new"),
        agent(None, "new", status="working"),
        agent(2, "new", status="done"),
    ]
    for state in states:
        if omit:
            state.pop("interactive_ready")
            if state["completion_seq"] is None:
                state.pop("completion_seq")
        else:
            state["interactive_ready"] = False
    out, calls, result = run(tmp_path, states)
    assert out.returncode == 0, result
    assert calls["calls"][3][1:4] == ["prompt", "test-pane", "/clear"]
    assert [a[3] for a in prompts(calls)][::2] == ["/clear", "/gg-ship"]
    assert result["state"] == "complete"


def test_missing_read_completion_evidence_never_sends_ship(tmp_path: Path) -> None:
    initial = agent(None, status="working")
    initial.pop("completion_seq")
    after_clear = agent(None, "new")
    after_clear.pop("completion_seq")
    out, calls, result = run(tmp_path, [initial, agent(1, status="done"), after_clear])
    assert out.returncode == 1
    assert len(prompts(calls)) == 2
    assert result == {"state": "failed", "stage": "timeout"}


@pytest.mark.parametrize("value", ["1", True, -1])
def test_malformed_completion_sequence_never_sends(tmp_path: Path, value: Any) -> None:
    out, calls, result = run(tmp_path, [agent(1, status="working", completion_seq=value)])
    assert out.returncode == 1
    assert result == {"state": "failed", "stage": "unsupported_identity"}
    assert prompts(calls) == []


def test_missing_initial_turn_completion_never_clears(tmp_path: Path) -> None:
    initial = agent(None, status="working")
    initial.pop("completion_seq")
    idle = agent(None)
    idle.pop("completion_seq")
    out, calls, result = run(tmp_path, [initial, idle])
    assert out.returncode == 1
    assert result == {"state": "failed", "stage": "timeout"}
    assert prompts(calls) == []


@pytest.mark.parametrize("read_options", [{"read_denied": True}, {"receipt_content": "partial"}])
def test_completed_read_turn_requires_positive_full_read_receipt(
    tmp_path: Path, read_options: dict[str, Any]
) -> None:
    out, calls, result = run(
        tmp_path,
        [agent(1, status="working"), agent(2), agent(2, "new"), agent(3, "new")],
        **read_options,
    )
    assert out.returncode == 1
    assert len(prompts(calls)) == 2
    assert result == {"state": "failed", "stage": "read_failed"}


def test_empty_saved_handoff_never_clears(tmp_path: Path) -> None:
    handoff, env = setup(tmp_path, [agent(1, status="working"), agent(2)])
    handoff.write_text("")
    out = subprocess.run(
        [sys.executable, str(SCRIPT), str(handoff), "--run", "--timeout", "2"],
        env=env,
        capture_output=True,
        text=True,
        timeout=5,
    )
    assert out.returncode == 1
    result = json.loads(Path(json.loads(out.stdout)["status_path"]).read_text())
    assert result == {"state": "failed", "stage": "handoff_empty"}
    assert prompts(json.loads((tmp_path / "herdr.json").read_text())) == []
