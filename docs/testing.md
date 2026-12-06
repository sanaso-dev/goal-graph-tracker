# Testing

Status: Active

## 変更領域と command

依存は `uv sync --frozen` で入れ、`.venv/bin/` のツールを直接呼ぶ。
pytest の前にテスト用 DB を `docker compose up -d --wait` で起動する（停止は `docker compose down`）。

| 変更した領域                      | 実行する command                                       | gate     |
| --------------------------------- | ------------------------------------------------------ | -------- |
| `src/` `tests/`                   | `.venv/bin/pytest`                                     | 手動のみ |
| `src/` `tests/`                   | `.venv/bin/ruff check . && .venv/bin/ruff format --check .` | 手動のみ |
| `src/` `tests/`                   | `.venv/bin/mypy src tests`                             | 手動のみ |
| `.claude/skills/gg-ship/bin/gg`、`src/goalgraph/connection.py` | `.venv/bin/pytest tests/test_connection.py tests/test_review_regressions.py`（上の pytest に含まれる。env ファイルの解決と、`GG_TOOL_ROOT` 付きで `.venv/bin/gg` を起動した end-to-end を検査する）。加えて手動で、`.env.local` にテスト用 DB の `GG_DB_*` を書き、`.goalgraph.toml` のある Git リポジトリで `.claude/skills/gg-ship/bin/gg show` が JSON を返すこと、symlink 経由（[deployment.md](deployment.md) の「インストール」の確認）でも動くこと | 手動のみ |
| `.claude/skills/gg-ship/bin/check-brief`、templates の固定の文 | `.venv/bin/pytest tests/test_check_brief.py`（上の pytest に含まれる。hook の判定と、必須の文言がテンプレートとずれていないことを検査する） | 手動のみ |
| `.claude/skills/gg-ship/bin/gg-ship-pin-lead` | `.venv/bin/pytest tests/test_gg_ship_pin_lead.py`（上の pytest に含まれる。偽の socket で、送る `agent.view.set` の並び順と、herdr の外とエラーのときの振る舞いを検査する） | 手動のみ |
| `.claude/skills/gg-ship/bin/gg-ship-wait-child` | `.venv/bin/pytest tests/test_gg_ship_wait_child.py`（上の pytest に含まれる。偽の `herdr` と `gg` で、既知の最終 outcome だけ・割当時の `--after-event-id` による旧結果除外と開始前の結果回収・blocked への変化・agent の消滅・idle が `--stall-after` 秒続いたときに戻り、短い idle と前からある result と始めたときの blocked では戻らないこと、PATH の symlink から呼ばれても実体の隣の `gg` を使うことを検査する） | 手動のみ |
| `.claude/skills/gg-ship/bin/gg-ship-cycle-lead` | `.venv/bin/pytest tests/test_gg_ship_cycle_lead.py`（上の pytest に含まれる。偽の `herdr` で、本人の turn 完了 → `/clear` → native session 変更 → handoff Read 成功の receipt → `/gg-ship` の順序と、Read 不成功・blocked・timeout・identity 変更時に後続送信しないことを検査する） | 手動のみ |
| `.claude/skills/gg-view/bin/gg-view` | `.venv/bin/pytest tests/test_gg_view.py`（上の pytest に含まれる。偽の `gg` で、Root の見出しと Mini Goal の表の形、STATE の判定（ready / blocked / waiting）、`--all` の cancelled、Root・Mini Goal が無いとき、制御文字、gg のエラーを stderr と同じ exit code で返すこと、PATH の symlink から呼ばれても実体側の `gg` を使うことを検査する） | 手動のみ |
| `deploy/symlinks.txt`、`.claude/skills/` への Skill・`bin/` の helper の追加 | `.venv/bin/pytest tests/test_install_links.py`（上の pytest に含まれる。一覧の source が実在し target が重複しないこと、Skill と PATH に置く helper が一覧に載っていること、deployment.md が行を写さず一覧を参照することを検査する） | 手動のみ |
| `src/goalgraph/move.py`、contract の「Event の id を持つ field」 | `.venv/bin/pytest tests/test_move.py`（上の pytest に含まれる。移行先はテスト用 DB の中に一時的な database を作る。付け直し、中止の条件、移行元を変えないこと、同じ DB での `LOCK_TIMEOUT` を検査する） | 手動のみ |
| `.claude/skills/gg-ship/`（SKILL.md、references、templates） | `evals/gg-ship/scenarios.md` の手順で eval を実行し、各シナリオの期待結果を満たすこと | 手動のみ |

## Test 環境とツールチェーン

- Python 3.11（`.python-version`）、uv 0.9.17 以上
- `subagent-merge` eval fixture の作成には zsh と `~/.config/shell/git-worktree-helpers.sh` が必要。synthetic Worktree は sandbox の親の一時配置（現行 helper の互換用 `.worktrees/` を含む）へ helper で作る。実ユーザー用の `~/worktrees/<tool>/` は使わない
- Docker Compose。テスト用 DB はリポジトリ直下の `compose.yaml`（PostgreSQL 17、`127.0.0.1:55432`、データは tmpfs）
- テストは `GG_TEST_DATABASE_URL`（既定は上記 compose）にだけ接続し、本番用の `PG*` 環境変数と `.env.local` を読まない（`cli.run` に接続文字列を直接渡す。`tests/test_connection.py` の end-to-end は一時ディレクトリの env ファイルにテスト用 DB を書く）
- test session ごとに専用の PostgreSQL schema（`gg_test_<ランダム>`）を作って `schema.sql` を適用し、終了時に削除する。別 worktree の test session と並行して実行できる。`GG_TEST_DATABASE_URL` に本番 DB を指定しない
- test ごとに一意の project_id を使い、test 間でデータを共有しない
- `gh` は PATH の先頭に置いた偽の `gh`（`tests/fake_gh.py` の `FakeGH`、fixture は `conftest.py` の `fake_gh`）に差し替え、実際の GitHub に接続しない。偽の `gh` は登録した exit code・stdout・stderr を返し、呼び出しを記録する
- `tests/test_concurrency.py` は、片方の transaction が lock を保持した状態で別の command を実行し、直列化と不変条件（非循環・到達可能性・Lost Update なし）を確認する
- `deploy/production/` または `schema.sql` の権限を変えたときは、下記の手動確認に加えて `gg_app` で `gg` の変更系 command が通ることと、`events` の UPDATE が拒否されることを確認する
- `deploy/production/` を変えたときは、一時ディレクトリへコピーして自己署名証明書で起動し、`GG_DB_SSLMODE=verify-full` で `gg_app` が接続できることを手動で確認する

## baseline との差分

| 項目             | このリポジトリでの扱い |
| ---------------- | ---------------------- |
| Mutation Testing | 未導入                 |
| AI Eval          | `/gg-ship` の振る舞いをシナリオで検証する（`evals/gg-ship/`）。自動化しない。最終的な合格判定は GOAL.md §15 Phase 5 の実開発 |
