"""インストールで張る symlink の一覧（deploy/symlinks.txt）の整合。

一覧が正本で、docs/deployment.md と外部のセットアップ script はそれを読む。
Skill や helper を足したのに一覧へ足し忘れること、一覧の source が無いこと、
deployment.md に行を写して二重化することを検出する。
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIST = ROOT / "deploy" / "symlinks.txt"
SKILLS = ROOT / ".claude" / "skills"
# install 先の絶対パスで hook として呼ばれ、PATH には置かない
NOT_ON_PATH = {SKILLS / "gg-ship" / "bin" / "check-brief"}


def _entries() -> list[tuple[str, str]]:
    entries = []
    for line in LIST.read_text().splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        fields = line.split()
        assert len(fields) == 2, f"source と target の 2 列でない: {line!r}"
        entries.append((fields[0], fields[1]))
    return entries


def test_sources_exist_and_targets_are_unique() -> None:
    entries = _entries()
    for src, dst in entries:
        assert (ROOT / src).exists(), src
        assert dst.startswith((".claude/skills/", ".local/bin/")), dst
        if dst.startswith(".local/bin/"):
            assert (ROOT / src).is_file(), src
            assert (ROOT / src).stat().st_mode & 0o111, f"実行権限が無い: {src}"
    targets = [dst for _, dst in entries]
    assert len(targets) == len(set(targets))


def test_every_skill_and_helper_is_listed() -> None:
    sources = {ROOT / src for src, _ in _entries()}
    expected = {p for p in SKILLS.iterdir() if (p / "SKILL.md").is_file()}
    expected |= {p for p in SKILLS.glob("*/bin/*") if p.is_file()} - NOT_ON_PATH
    assert expected - sources == set()


def test_deployment_doc_reads_the_list_instead_of_copying_it() -> None:
    doc = (ROOT / "docs" / "deployment.md").read_text()
    assert "deploy/symlinks.txt" in doc
    for src, _ in _entries():
        assert f'"$TOOL_ROOT/{src}"' not in doc, src
