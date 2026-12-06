"""旗振り役を herdr の agent 一覧の先頭に固定する script の振る舞い。

対象は .claude/skills/gg-ship/bin/gg-ship-pin-lead。
"""

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

SKILL = Path(__file__).resolve().parents[1] / ".claude" / "skills" / "gg-ship"
SCRIPT = SKILL / "bin" / "gg-ship-pin-lead"


class FakeHerdr:
    """herdr の socket API の代わり。受け取った request を記録し、登録した response を返す。"""

    def __init__(self, path: Path, response: dict[str, Any]) -> None:
        self.path = path
        self.response = response
        self.requests: list[dict[str, Any]] = []
        self._server = socket.socket(socket.AF_UNIX)
        self._server.bind(str(path))
        self._server.listen(1)
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        conn, _ = self._server.accept()
        with conn:
            data = b""
            while not data.endswith(b"\n"):
                chunk = conn.recv(4096)
                if not chunk:
                    break
                data += chunk
            request = json.loads(data)
            self.requests.append(request)
            conn.sendall((json.dumps({"id": request["id"], **self.response}) + "\n").encode())

    def close(self) -> None:
        self._server.close()
        self._thread.join(timeout=5)


@pytest.fixture
def socket_dir() -> Iterator[Path]:
    # AF_UNIX のパス長の上限（macOS は 104 byte）に収めるため、短い一時ディレクトリを使う
    with tempfile.TemporaryDirectory(dir="/tmp") as d:
        yield Path(d)


def _run(env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    base = {k: v for k, v in os.environ.items() if not k.startswith("HERDR_")}
    return subprocess.run(
        [sys.executable, str(SCRIPT)],
        env={**base, **env},
        capture_output=True,
        text=True,
        timeout=10,
    )


def test_sets_agent_view_that_puts_role_first_then_priority(socket_dir: Path) -> None:
    path = socket_dir / "herdr.sock"
    result = {"type": "agent_view", "active": True, "source": "custom:ship"}
    fake = FakeHerdr(path, {"result": result})
    try:
        out = _run({"HERDR_SOCKET_PATH": str(path)})
    finally:
        fake.close()

    assert out.returncode == 0, out.stderr
    assert len(fake.requests) == 1
    request = fake.requests[0]
    assert request["method"] == "agent.view.set"
    params = request["params"]
    assert params["source"] == "custom:ship"
    # role（旗振り役が報告する "Lead Session"）を持つ agent が先。
    # 残りは agent_panel_sort = "priority" と同じ順
    assert params["sort"] == [
        {"field": {"token": "role"}},
        {"field": "attention", "order": "desc"},
        {"field": "state_change_seq", "order": "desc"},
    ]
    assert "filter" not in params
    assert json.loads(out.stdout)["result"]["active"] is True


def test_outside_herdr_does_nothing(socket_dir: Path) -> None:
    out = _run({})

    assert out.returncode == 0
    assert json.loads(out.stdout) == {"skipped": "HERDR_SOCKET_PATH is not set"}


def test_api_error_is_reported_with_nonzero_exit(socket_dir: Path) -> None:
    path = socket_dir / "herdr.sock"
    fake = FakeHerdr(path, {"error": {"code": "invalid_params", "message": "bad sort"}})
    try:
        out = _run({"HERDR_SOCKET_PATH": str(path)})
    finally:
        fake.close()

    assert out.returncode == 1
    assert json.loads(out.stdout)["error"]["code"] == "invalid_params"
