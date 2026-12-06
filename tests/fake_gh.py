"""PATH の先頭に置く偽の `gh`。実際の GitHub に接続しない（docs/testing.md）。"""

import json
import stat
import sys
from pathlib import Path
from typing import Any

HOST = "ghe.example.com"
REPO = f"{HOST}/org/repo"


def issue_body(number: int, **overrides: Any) -> dict[str, Any]:
    body = {
        "number": number,
        "title": f"Issue {number}",
        "state": "open",
        "state_reason": None,
        "labels": [{"name": "high-priority"}],
        "assignees": [{"login": "alice"}],
        "html_url": f"https://{REPO}/issues/{number}",
        "body": "本文は返さない",
    }
    return {**body, **overrides}


class FakeGH:
    """`gh api --hostname H repos/O/R/issues/N` に、登録した応答を返す偽の gh。"""

    def __init__(self, directory: Path) -> None:
        self.responses_file = directory / "responses.json"
        self.calls_file = directory / "calls.jsonl"
        self.responses: dict[str, dict[str, Any]] = {}
        self._save()
        script = directory / "gh"
        script.write_text(
            f"""#!{sys.executable}
import json, sys
argv = sys.argv[1:]
with open({str(self.calls_file)!r}, "a") as f:
    f.write(json.dumps(argv) + "\\n")
host = argv[argv.index("--hostname") + 1]
path = argv[-1]
responses = json.load(open({str(self.responses_file)!r}))
r = responses.get(host + "/" + path, {{"exit": 1, "stdout": '{{"status": "404"}}',
                                     "stderr": "gh: Not Found (HTTP 404)"}})
sys.stdout.write(r.get("stdout", ""))
sys.stderr.write(r.get("stderr", ""))
sys.exit(r["exit"])
""",
            encoding="utf-8",
        )
        script.chmod(script.stat().st_mode | stat.S_IXUSR)

    def _save(self) -> None:
        self.responses_file.write_text(json.dumps(self.responses), encoding="utf-8")

    def respond(self, number: int, *, exit: int = 0, body: Any = None, stderr: str = "") -> None:
        if body is None and exit == 0:
            body = issue_body(number)
        stdout = "" if body is None else json.dumps(body)
        self.responses[f"{HOST}/repos/org/repo/issues/{number}"] = {
            "exit": exit,
            "stdout": stdout,
            "stderr": stderr,
        }
        self._save()

    def calls(self) -> list[list[str]]:
        if not self.calls_file.exists():
            return []
        return [json.loads(line) for line in self.calls_file.read_text().splitlines()]
