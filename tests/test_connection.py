"""接続先の解決（docs/contract.md の「接続先」節）。"""

import json
import os
import subprocess
from pathlib import Path

import pytest
from psycopg.conninfo import conninfo_to_dict

from goalgraph import connection
from goalgraph.errors import GGError
from tests.conftest import TEST_DATABASE_URL

REPO = Path(__file__).resolve().parents[1]


def _tool_root(tmp_path: Path, files: dict[str, str]) -> Path:
    root = tmp_path / "tool"
    root.mkdir()
    for name, text in files.items():
        (root / name).write_text(text, encoding="utf-8")
    return root


def _error(excinfo: pytest.ExceptionInfo[GGError]) -> str:
    return excinfo.value.code


# --- database を指定した Project ---


def test_named_database_reads_its_own_env_file(tmp_path: Path) -> None:
    root = _tool_root(
        tmp_path,
        {
            ".env.local": "GG_DB_HOST=main\n",
            ".env.lake.local": "GG_DB_HOST=lake-db\nGG_DB_PORT=6543\nGG_DB_SSLMODE=verify-full\n",
        },
    )

    resolved = connection.resolve("lake", root, {})

    params = conninfo_to_dict(resolved.conninfo)
    assert (params["host"], params["port"], params["sslmode"]) == ("lake-db", "6543", "verify-full")
    assert resolved.strip_pg is True
    assert resolved.warning is None


def test_named_database_without_env_file_does_not_fall_back(tmp_path: Path) -> None:
    root = _tool_root(tmp_path, {".env.local": "GG_DB_HOST=main\n"})

    with pytest.raises(GGError) as e:
        connection.resolve("lake", root, {})

    assert _error(e) == "DATABASE_NOT_CONFIGURED"


def test_named_database_env_file_without_gg_db_keys_is_not_configured(tmp_path: Path) -> None:
    root = _tool_root(tmp_path, {".env.lake.local": "# empty\n"})

    with pytest.raises(GGError) as e:
        connection.resolve("lake", root, {})

    assert _error(e) == "DATABASE_NOT_CONFIGURED"


def test_named_database_without_tool_root_is_not_configured() -> None:
    with pytest.raises(GGError) as e:
        connection.resolve("lake", None, {})

    assert _error(e) == "DATABASE_NOT_CONFIGURED"


@pytest.mark.parametrize("line", ["PGHOST=x\n", "GG_ACTOR=x\n"])
def test_named_database_env_file_accepts_only_gg_db_keys(tmp_path: Path, line: str) -> None:
    root = _tool_root(tmp_path, {".env.lake.local": f"GG_DB_HOST=h\n{line}"})

    with pytest.raises(GGError) as e:
        connection.resolve("lake", root, {})

    assert _error(e) == "ENV_FILE_INVALID"


def test_named_database_still_takes_non_db_settings_from_env_local(tmp_path: Path) -> None:
    root = _tool_root(
        tmp_path,
        {
            ".env.local": "PGHOST=main\nGG_DB_HOST=main\nGG_ACTOR=me\nGG_GITHUB_HOSTS=ghe\n",
            ".env.lake.local": "GG_DB_HOST=lake-db\n",
        },
    )

    resolved = connection.resolve("lake", root, {"GG_GITHUB_HOSTS": "from-env"})

    assert resolved.env_set == {"GG_ACTOR": "me"}
    assert conninfo_to_dict(resolved.conninfo)["host"] == "lake-db"


# --- database を指定しない Project ---


def test_default_database_reads_gg_db_keys_from_env_local(tmp_path: Path) -> None:
    root = _tool_root(
        tmp_path,
        {".env.local": "GG_DB_HOST=main\nGG_DB_NAME=goalgraph\nGG_DB_OPTIONS=-c search_path=s\n"},
    )

    resolved = connection.resolve(None, root, {})

    params = conninfo_to_dict(resolved.conninfo)
    assert (params["host"], params["dbname"], params["options"]) == (
        "main",
        "goalgraph",
        "-c search_path=s",
    )
    assert resolved.strip_pg is True
    assert resolved.warning is None


def test_env_local_mixing_pg_and_gg_db_keys_is_invalid(tmp_path: Path) -> None:
    root = _tool_root(tmp_path, {".env.local": "GG_DB_HOST=main\nPGPORT=5432\n"})

    with pytest.raises(GGError) as e:
        connection.resolve(None, root, {})

    assert _error(e) == "ENV_FILE_INVALID"


def test_unknown_gg_db_key_is_invalid(tmp_path: Path) -> None:
    root = _tool_root(tmp_path, {".env.local": "GG_DB_HSOT=main\n"})

    with pytest.raises(GGError) as e:
        connection.resolve(None, root, {})

    assert _error(e) == "ENV_FILE_INVALID"


def test_empty_gg_db_value_is_treated_as_unset(tmp_path: Path) -> None:
    root = _tool_root(tmp_path, {".env.local": "GG_DB_HOST=main\nGG_DB_PASSWORD=\n"})

    resolved = connection.resolve(None, root, {})

    assert "password" not in conninfo_to_dict(resolved.conninfo)


def test_gg_db_in_process_environment_is_ignored(tmp_path: Path) -> None:
    root = _tool_root(tmp_path, {".env.lake.local": "GG_DB_HOST=lake-db\n"})

    resolved = connection.resolve("lake", root, {"GG_DB_HOST": "from-env", "GG_DB_PORT": "1"})

    params = conninfo_to_dict(resolved.conninfo)
    assert params["host"] == "lake-db"
    assert "port" not in params


# --- 移行期間の fallback（.env.local が PG* だけ） ---


def test_legacy_env_local_keeps_current_behavior_with_warning(tmp_path: Path) -> None:
    root = _tool_root(tmp_path, {".env.local": "PGHOST=h\nPGUSER=u\nGG_ACTOR=me\n"})

    resolved = connection.resolve(None, root, {"PGUSER": "from-env"})

    assert resolved.conninfo == ""
    assert resolved.strip_pg is False
    assert resolved.env_set == {"PGHOST": "h", "GG_ACTOR": "me"}
    assert resolved.warning is not None
    assert "GG_DB_" in resolved.warning


def test_without_tool_root_default_database_uses_libpq_environment() -> None:
    resolved = connection.resolve(None, None, {"PGHOST": "h"})

    assert (resolved.conninfo, resolved.strip_pg, resolved.env_set) == ("", False, {})
    assert resolved.warning is not None


# --- env ファイルの形式 ---


@pytest.mark.parametrize(
    "line", ["export GG_DB_HOST=s3cret\n", "GG_DB_HOST\n", "1BAD=s3cret\n", "=s3cret\n"]
)
def test_malformed_env_file_line_is_rejected_without_value(tmp_path: Path, line: str) -> None:
    root = _tool_root(tmp_path, {".env.local": f"# c\n{line}"})

    with pytest.raises(GGError) as e:
        connection.resolve(None, root, {})

    assert _error(e) == "ENV_FILE_INVALID"
    assert "line 2" in e.value.message
    assert "s3cret" not in json.dumps(e.value.to_json())


def test_env_file_value_is_taken_verbatim_and_cr_is_stripped(tmp_path: Path) -> None:
    root = _tool_root(tmp_path, {".env.local": "# c\r\n\r\nGG_DB_PASSWORD='a=b'\r\n"})

    resolved = connection.resolve(None, root, {})

    assert conninfo_to_dict(resolved.conninfo)["password"] == "'a=b'"


def test_apply_strips_pg_environment_and_sets_missing_values() -> None:
    env = {"PGHOST": "other", "PGSSLMODE": "verify-full", "PATH": "/bin", "GG_ACTOR": "keep"}
    resolved = connection.Resolved("host=h", {"GG_GITHUB_HOSTS": "ghe"}, True, None)

    connection.apply(resolved, env)

    assert env == {"PATH": "/bin", "GG_ACTOR": "keep", "GG_GITHUB_HOSTS": "ghe"}


# --- end-to-end（.venv/bin/gg を GG_TOOL_ROOT 付きで起動する） ---


def _test_db_env_lines() -> str:
    names = {
        "host": "GG_DB_HOST",
        "port": "GG_DB_PORT",
        "user": "GG_DB_USER",
        "password": "GG_DB_PASSWORD",
        "dbname": "GG_DB_NAME",
        "options": "GG_DB_OPTIONS",
    }
    params = conninfo_to_dict(TEST_DATABASE_URL)
    return "".join(f"{names[k]}={v}\n" for k, v in params.items() if k in names and v)


def _work_repo(path: Path, toml: str) -> Path:
    path.mkdir()
    subprocess.run(["git", "-C", str(path), "init", "-q"], check=True)
    (path / ".goalgraph.toml").write_text(toml, encoding="utf-8")
    return path


def _gg(cwd: Path, **env: str) -> subprocess.CompletedProcess[str]:
    base = {k: v for k, v in os.environ.items() if not k.startswith(("PG", "GG_"))}
    return subprocess.run(
        [str(REPO / ".venv/bin/gg"), "show"],
        cwd=cwd,
        env={**base, **env},
        capture_output=True,
        text=True,
        check=False,
    )


def test_named_database_connects_ignoring_shell_pg_variables(tmp_path: Path) -> None:
    root = _tool_root(
        tmp_path,
        {".env.local": "GG_DB_HOST=main.invalid\n", ".env.lake.local": _test_db_env_lines()},
    )
    work = _work_repo(tmp_path / "work", 'project_id = "e2e-lake"\ndatabase = "lake"\n')

    result = _gg(
        work,
        GG_TOOL_ROOT=str(root),
        PGHOST="other.invalid",
        PGSSLMODE="verify-full",
        PGPASSWORD="wrong",
    )

    assert result.returncode == 0, result.stdout
    assert json.loads(result.stdout)["project_id"] == "e2e-lake"
    assert result.stderr == ""


def test_legacy_env_local_connects_and_warns_on_stderr(tmp_path: Path) -> None:
    legacy = _test_db_env_lines().replace("GG_DB_NAME", "PGDATABASE").replace("GG_DB_", "PG")
    root = _tool_root(tmp_path, {".env.local": legacy})
    work = _work_repo(tmp_path / "work", 'project_id = "e2e-legacy"\n')

    result = _gg(work, GG_TOOL_ROOT=str(root))

    assert result.returncode == 0, result.stdout
    assert json.loads(result.stdout)["project_id"] == "e2e-legacy"
    assert "GG_DB_" in result.stderr


def test_missing_named_database_is_reported_as_json(tmp_path: Path) -> None:
    root = _tool_root(tmp_path, {".env.local": _test_db_env_lines()})
    work = _work_repo(tmp_path / "work", 'project_id = "e2e-missing"\ndatabase = "lake"\n')

    result = _gg(work, GG_TOOL_ROOT=str(root))

    assert result.returncode == 1
    assert json.loads(result.stdout)["error"] == "DATABASE_NOT_CONFIGURED"


@pytest.mark.parametrize("value", ['"Lake"', '"../x"', '"a.b"', "1"])
def test_invalid_database_name_is_project_not_configured(tmp_path: Path, value: str) -> None:
    work = _work_repo(tmp_path / "work", f'project_id = "p"\ndatabase = {value}\n')

    result = _gg(work, GG_TOOL_ROOT=str(tmp_path))

    assert json.loads(result.stdout)["error"] == "PROJECT_NOT_CONFIGURED"
