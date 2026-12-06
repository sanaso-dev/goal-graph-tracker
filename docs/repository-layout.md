# Repository layout

Status: Active

## Top-level directory

| Path                 | 責務                                                             | 配置規則                                                                      |
| -------------------- | ---------------------------------------------------------------- | ----------------------------------------------------------------------------- |
| `README.md`、`README.jp.md` | 英語・日本語の製品紹介と導入の入口 | リポジトリ直下に置き、導入手順は [deployment.md](deployment.md) に集約する |
| `GOAL.md`            | 設計・実装依頼書                                                 | 設計の正本。変更は documents-architecture に従う                              |
| `docs/`              | 主要 document。索引は [document-routing.md](document-routing.md) | 一時的な document を直下に置かない                                            |
| `src/goalgraph/`     | `gg` CLI 本体（Python package）と `schema.sql`                   | 実装コードはすべてここに置く                                                  |
| `tests/`             | pytest による test                                               | `src/goalgraph/` の外部から観測できる振る舞いを検証する                       |
| `compose.yaml`       | テスト専用 PostgreSQL                                            | テスト以外の用途に使わない                                                    |
| `deploy/production/` | 本番 PostgreSQL の compose と設定（[deployment.md](deployment.md)） | 秘密（`.env`、`certs/`）は置くが git 管理しない                               |
| `deploy/symlinks.txt` | `/gg-ship` と `/gg-view` のインストールで張る symlink の一覧（正本。[deployment.md](deployment.md) の「インストール」） | 1 行に、リポジトリ相対の source と `$HOME` 相対の target を空白で区切る。Skill や `bin/` の helper を足したら同じ変更で 1 行足す（`tests/test_install_links.py` が検査する） |
| `.env.local` `.env.<database>.local` | `gg` の DB 接続パラメータ（git 管理しない）。後者は `.goalgraph.toml` に `database` を書いた Project 用 | `.env.local.example` が雛形                                                   |
| `.claude/skills/gg-ship/` | `/gg-ship` Skill（`SKILL.md`、`references/`、`templates/`、`bin/gg` wrapper、`bin/check-brief` hook、`bin/gg-ship-pin-lead`、`bin/gg-ship-wait-child`、`bin/gg-ship-cycle-lead`） | CLI のロジックを置かない。`bin/gg` は本リポジトリの場所を `GG_TOOL_ROOT` で渡して `.venv/bin/gg` を起動するだけ。`bin/check-brief` は brief の必須項目を検査する PreToolUse hook、`bin/gg-ship-pin-lead` は herdr の agent 一覧で旗振り役を先頭に固定する、`bin/gg-ship-wait-child` は herdr の子 Session の result・入力待ち・長い idle を待つ（いずれも標準ライブラリだけ）。`bin/gg-ship-cycle-lead` は旗振り役の handoff 後に本人の context を切り替える。これら 3 つは `~/.local/bin` に symlink して PATH の名前で呼ぶ（一覧は `deploy/symlinks.txt`） |
| `.claude/skills/gg-view/` | `/gg-view` Skill（`SKILL.md`、`bin/gg-view`）。Root と Mini Goal の状態を表で出す読み取り専用の Skill。`disable-model-invocation` で `/gg-view` の手動起動に限る | `bin/gg-view` は `gg brief` の JSON を整形するだけで、CLI のロジックを置かない。gg は実体パスから `../gg-ship/bin/gg` を解決する。標準ライブラリだけ。`~/.local/bin` に symlink して PATH の名前で呼ぶ（一覧は `deploy/symlinks.txt`） |
| `.claude/settings.json` | このリポジトリを開発する Claude Code の permission（検証 command と `gh` の Issue / PR 操作の allow、`.env.local` の Read の deny） | 秘密を書かない。`/gg-ship` の対象リポジトリ向けの推奨の許可（[deployment.md](deployment.md)）とは別物 |
| `evals/gg-ship/`        | `/gg-ship` の eval（シナリオ、`evals.json`、サンドボックスを作る script）（[testing.md](testing.md)） | テスト用 DB 専用。Skill directory の外に置き、配布物に含めない |

GOAL.md §13 の `scripts/gg.py` 単一ファイル構成に対し、本体を `src/goalgraph/` の package に置き、Skill 側は wrapper だけを持つ。
`bin/gg` は実体パスからリポジトリを解決するため、Skill directory を symlink で `~/.claude/skills/` に公開して他のリポジトリから使う（手順は [deployment.md](deployment.md) の「インストール」）。

## 一時的な document と作業ファイル

| 種別                                   | 置き場                                   | git 管理                |
| -------------------------------------- | ---------------------------------------- | ----------------------- |
| progress・並列作業の分担      | GitHub Issue（tracker は documents-architecture.md） | Git 外                  |
| context 切替用 handoff・helper の status/log | OS の temporary directory。一意な private directory を使う。進捗の正本は DB | Git 外 |

## 手で編集しないもの

| Path      | 理由                   | 変更方法                                                |
| --------- | ---------------------- | ------------------------------------------------------- |
| `uv.lock` | uv が生成する lockfile | `pyproject.toml` を変更し、ユーザー確認のうえ `uv lock` |
