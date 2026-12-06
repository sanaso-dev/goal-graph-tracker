# アーキテクチャ

Status: Active

## 概要

`gg` CLI は Goal Graph（Goal / DAG / Issue 関連付け / Timeline）を外部 PostgreSQL に保存し、GitHub Issue は `gh` CLI 経由で参照する。
Agent の実行制御は Claude Code の責務で、本リポジトリは Storage 側だけを持つ（GOAL.md §2.5）。

| 項目                         | 選択                                                                  |
| ---------------------------- | --------------------------------------------------------------------- |
| アーキテクチャパターン       | `domain`（純粋）+ `io`（副作用）の 2 分割                             |
| 選定理由（決定表のどの行か） | バックエンド / CLI / バッチ・小規模。外部依存は PostgreSQL と `gh` の 2 つ |
| 依存の向き                   | CLI → domain / io。domain は io に依存しない                          |
| インターフェース定義方法     | Protocol は使わず module 関数で分ける。DB 接続は psycopg の Connection を引数で渡す |

## Runtime component

```
Claude Code (/gg-ship Skill, /gg-view Skill)
        │  .claude/skills/gg-ship/bin/gg（/gg-view は .claude/skills/gg-view/bin/gg-view 経由で gg brief だけを呼ぶ）
        ▼
gg CLI (src/goalgraph/cli.py)  ── JSON 入出力
        │
        ├── PostgreSQL（goals / goal_edges / goal_issues / events）
        └── gh CLI → GitHub Issues
```

`/gg-ship` Skill 内の役割分担（旗振り役 / Mini Goal 担当 / subagent）と、各層が `gg` に書く範囲は `SKILL.md` が正本。どの層も `gg` の公開インターフェースだけを使う。

## IO 境界

- PostgreSQL: 接続情報は tool root（`bin/gg` が `GG_TOOL_ROOT` で渡す goal-graph リポジトリ）の env ファイルの `GG_DB_*` から組み立て、`.goalgraph.toml` の `database` で env ファイルを選ぶ。`sslmode=verify-full` で TLS とサーバー証明書を検証する。接続前にプロセスの `PG*` 環境変数を取り除く（移行期間の fallback を除く。[contract.md](contract.md) の「接続先」、GOAL.md §13、[deployment.md](deployment.md)）
- GitHub: `gh` CLI のサブプロセス呼び出しに限る。既存の `gh` 認証を使う
- 標準出力: 成功・失敗とも構造化 JSON を返す。人が読む表は `gg` に足さず、`/gg-view` の `bin/gg-view` が `gg brief` の JSON を整形して出す（Goal Graph の状態を持たず、何も変更しない）
- herdr（`/gg-ship` Skill 側。`gg` は使わない）: `herdr` CLI のサブプロセス呼び出しに限る。CLI に無い agent 一覧の並び順の変更だけは、`bin/gg-ship-pin-lead` が `HERDR_SOCKET_PATH` の socket API（`agent.view.set`）を直接呼ぶ。子 Session を待つ `bin/gg-ship-wait-child` は `herdr agent get` と `bin/gg log list` を繰り返し呼び、割当時の `--after-event-id` より新しい最終 outcome だけを返す。割当・target・回収済みの参照は既存 Timeline の fact として旗振り役が記録する。`bin/gg-ship-cycle-lead` は、旗振り役の turn 完了後に本人の context を一度だけ切り替える。handoff・読込成功 receipt・切替 status/log は OS の temporary directory に置く（手順は [lead-handoff.md](../.claude/skills/gg-ship/references/lead-handoff.md)）。これらの helper は Goal Graph の状態を持たない

## Module と依存方向

| Module                     | 層             | 責務                                                                 |
| -------------------------- | -------------- | -------------------------------------------------------------------- |
| `cli.py`                   | entrypoint     | 引数解析、接続と transaction の境界、例外から JSON エラーへの変換    |
| `service.py`               | use case       | command ごとの処理。Project lock → 読み込み → domain で検査 → 書き込み |
| `domain.py` `errors.py`    | domain（純粋） | 型、ID 採番、循環・到達可能性・連鎖失効の判定、base の復元           |
| `store.py`                 | io             | SQL（すべてパラメータ化）。commit しない                             |
| `gitinfo.py` `config.py`   | io             | 検証対象 Revision と Git root の取得、project_id（Git root の `.goalgraph.toml`）と actor の解決。`database` の名前もここで読む |
| `connection.py`            | io             | tool root の env ファイルの読み込みと接続文字列の決定。環境変数への反映（`PG*` の除去を含む）は `apply` に分ける |
| `move.py`                  | 管理者用 script | 1 つの Project を別の DB へ移す（`python -m goalgraph.move`）。`gg` の command ではなく、Skill から使わない。`connection` で接続先を決める |
| `github.py`                | io             | `gh api` による Issue の取得と失敗の分類。本文・コメントは返さない   |
| `schema.sql`               | DB             | 4 table、制約、events の追記専用 trigger、`gg_app` への権限          |

`cli` → `service` → (`domain`, `store`, `github`)。`cli` は接続前に `config` と `connection` で接続先を決める。`domain` は他の module に依存しない（`errors` を除く）。

1 command = 1 transaction。変更系は transaction の最初に Project advisory lock を取り、Graph 全体（goals と goal_edges）をメモリに読み込んで domain の関数で検査する。
Graph 全体を読むのは 1 Project の Goal 数が小さい前提（数百程度）による。
