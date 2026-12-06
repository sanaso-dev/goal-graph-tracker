import json
import subprocess
from importlib.metadata import version
from pathlib import Path

import pytest

from goalgraph import cli
from tests.conftest import TEST_DATABASE_URL


def test_usage_error_is_json_with_exit_code_2() -> None:
    code, out = cli.run(["goal", "verify", "GOAL-001", "--project", "p"], TEST_DATABASE_URL)

    assert code == 2
    assert out["error"] == "USAGE"


def test_project_is_required(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)

    code, out = cli.run(["show"], TEST_DATABASE_URL)

    assert code == 1
    assert out["error"] == "PROJECT_NOT_CONFIGURED"


def _git_repo(path: Path, project_id: str | None = None) -> Path:
    """path に Git リポジトリを作る。project_id があれば root に .goalgraph.toml を commit する。"""
    path.mkdir(parents=True, exist_ok=True)
    git = ["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    git += ["-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null"]
    subprocess.run([*git, "init", "-q"], check=True)
    if project_id is not None:
        (path / ".goalgraph.toml").write_text(f'project_id = "{project_id}"\n')
        subprocess.run([*git, "add", ".goalgraph.toml"], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "init"], check=True)
    return path


def test_project_is_read_from_goalgraph_toml_at_git_root_from_subdirectory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    repo = _git_repo(tmp_path / "repo", "from-toml")
    (repo / "sub").mkdir()
    monkeypatch.chdir(repo / "sub")

    code, out = cli.run(["show"], TEST_DATABASE_URL)

    assert code == 0, out
    assert out["project_id"] == "from-toml"


def test_gg_project_id_environment_variable_is_ignored(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GG_PROJECT_ID", "from-env")
    monkeypatch.chdir(_git_repo(tmp_path / "repo", "from-toml"))

    code, out = cli.run(["show"], TEST_DATABASE_URL)

    assert code == 0, out
    assert out["project_id"] == "from-toml"


def test_each_repository_selects_its_own_project(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    a = _git_repo(tmp_path / "a", "project-a")
    b = _git_repo(tmp_path / "b", "project-b")

    monkeypatch.chdir(a)
    _, out_a = cli.run(["show"], TEST_DATABASE_URL)
    monkeypatch.chdir(b)
    _, out_b = cli.run(["show"], TEST_DATABASE_URL)

    assert (out_a["project_id"], out_b["project_id"]) == ("project-a", "project-b")


def test_goalgraph_toml_outside_git_root_is_not_used(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """親ディレクトリの別 Project へフォールバックしない。"""
    (tmp_path / ".goalgraph.toml").write_text('project_id = "parent"\n')
    monkeypatch.chdir(_git_repo(tmp_path / "repo"))

    code, out = cli.run(["show"], TEST_DATABASE_URL)

    assert (code, out["error"]) == (1, "PROJECT_NOT_CONFIGURED")


def test_goalgraph_toml_outside_git_repository_is_not_used(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / ".goalgraph.toml").write_text('project_id = "no-git"\n')
    monkeypatch.chdir(tmp_path)

    code, out = cli.run(["show"], TEST_DATABASE_URL)

    assert (code, out["error"]) == (1, "PROJECT_NOT_CONFIGURED")


def test_project_is_read_from_git_worktree(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    repo = _git_repo(tmp_path / "repo", "from-worktree")
    worktree = tmp_path / "wt"
    subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", str(worktree)], check=True)
    monkeypatch.chdir(worktree)

    code, out = cli.run(["show"], TEST_DATABASE_URL)

    assert code == 0, out
    assert out["project_id"] == "from-worktree"


def test_version_is_printed_as_text(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main(["--version"])

    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"gg {version('goalgraph')}"


def test_help_lists_commands_with_descriptions(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main(["--help"])

    out = capsys.readouterr().out
    assert exc.value.code == 0
    for command in ("goal", "edge", "issue", "show", "ready", "next", "log"):
        assert f"    {command} " in out
    assert "Current View" in out


def test_help_points_to_contract_for_json_shapes(capsys: pytest.CaptureFixture[str]) -> None:
    """利用する側が出力の JSON の形を推測しなくて済むよう、contract.md の場所を示す。"""
    contract = Path(cli.__file__).resolve().parents[2] / "docs" / "contract.md"

    with pytest.raises(SystemExit):
        cli.main(["--help"])

    out = capsys.readouterr().out
    assert contract.is_file()
    assert str(contract) in out


def test_invalid_project_id_is_rejected() -> None:
    code, out = cli.run(["show", "--project", "Bad Project"], TEST_DATABASE_URL)

    assert (code, out["error"]) == (1, "PROJECT_NOT_CONFIGURED")


def test_unreachable_database_is_reported_as_json() -> None:
    code, out = cli.run(
        ["show", "--project", "p"], "postgresql://gg:gg@127.0.0.1:1/x?connect_timeout=1"
    )

    assert (code, out["error"]) == (1, "DB_UNAVAILABLE")


def test_main_prints_single_json_object(capsys: pytest.CaptureFixture[str]) -> None:
    code = cli.main(["goal", "show"])

    assert code == 2
    assert capsys.readouterr().out.strip().startswith('{"error": "USAGE"')


def test_connection_error_does_not_leak_password() -> None:
    secret = "s3cret-pw-not-in-output"
    url = f"postgresql://gg:{secret}@127.0.0.1:55432/gg_test?connect_timeout=3"

    code, out = cli.run(["show", "--project", "p"], url)

    assert (code, out["error"]) == (1, "DB_UNAVAILABLE")
    assert secret not in json.dumps(out)
