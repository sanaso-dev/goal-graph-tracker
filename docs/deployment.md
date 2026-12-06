# 本番 DB の運用

Status: Active

Goal Graph のマスタ DB（PostgreSQL）は `deploy/production/` の compose で、リポジトリ外の任意のホストに立てる。
テスト用 DB（リポジトリ直下の `compose.yaml`）とは別物で、テストは本番 DB に接続しない。

## サーバー側（`deploy/production/` をホストへコピーして配置する）

| Path               | 内容                                                                                           | git 管理 |
| ------------------ | ---------------------------------------------------------------------------------------------- | -------- |
| `compose.yaml`     | PostgreSQL 17。`ssl=on`、`statement_timeout=30s`                                               | 追跡     |
| `pg_hba.conf`      | ネットワーク経由は `hostssl` + `scram-sha-256` のみ                                            | 追跡     |
| `initdb/01-roles.sh` | 初回起動時に `gg_app` ロールを作り、`goalgraph` DB への接続だけを許可する                    | 追跡     |
| `.env`             | `.env.example` をコピーして値を入れる                                                          | ignore   |
| `certs/server.crt` `certs/server.key` | サーバー証明書と秘密鍵。証明書の SAN に、クライアントが `PGHOST` に指定する名前を含める | ignore   |

`.env` のパラメータ:

| 変数                | 意味                                                         |
| ------------------- | ------------------------------------------------------------ |
| `POSTGRES_USER`     | schema 管理用ロール（owner）。schema 変更はこのロールで行う   |
| `POSTGRES_PASSWORD` | 上記のパスワード                                             |
| `GG_APP_PASSWORD`   | 通常利用ロール `gg_app` のパスワード。`gg` CLI はこのロールを使う |
| `GG_DB_BIND`        | 公開するアドレス（既定 `127.0.0.1`）                         |
| `GG_DB_PORT`        | 公開するポート（既定 `5432`）                                |

起動は `docker compose up -d --wait`。`initdb/` と `POSTGRES_*` は volume `pgdata` が空のときだけ反映される。
後から変えるときは SQL で変更する。

Linux ホストでは `certs/server.key` をコンテナ内の postgres ユーザー（uid 999）が読めて、かつ他のユーザーが読めない状態にする（`chown 999:999` と `chmod 600`）。

### schema の適用

`src/goalgraph/schema.sql` をホストへコピーし、schema 管理ロールで適用する。何度適用しても同じ結果になる（更新時も同じ手順）。
`gg_app` への table 権限（`goals` は SELECT/INSERT/UPDATE、`goal_edges` は SELECT/INSERT/DELETE、`events` は SELECT/INSERT のみ）もここで付与される。

```bash
docker compose exec -T postgres sh -c \
  'PGPASSWORD="$POSTGRES_PASSWORD" psql -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d goalgraph' < schema.sql
```

`gg` CLI は DDL を実行しない。

### 別のホストへ移す（DB ごと）

`pg_dump` / `pg_restore` で DB ごと移す。`events.id`（identity）と、それを参照する `data.blocker_resolved` が同じ値のまま移り、identity の続きの番号も引き継がれる。`gg` には export / import の command を持たせない（1 つの Project だけを別の DB へ移す必要が出たら、`events.id` の付け直しを含めて別に設計する）。

1. 移行中に書き込みが起きないよう、`/gg-ship` と `gg` を使う Session をすべて止める
2. 新しいホストに「サーバー側」の手順で compose を配置し、`docker compose up -d --wait` で起動する。`initdb/` が `gg_app` ロールを作る。`schema.sql` は適用しない（schema は dump に含まれる）
3. 移行元で dump を取る（custom format。ロールは含まれないが、`gg_app` への権限は含まれる）

   ```bash
   docker compose exec -T postgres sh -c \
     'PGPASSWORD="$POSTGRES_PASSWORD" pg_dump -Fc -U "$POSTGRES_USER" -d goalgraph' > goalgraph.dump
   ```

4. dump を新しいホストへ運び、空の `goalgraph` DB に戻す。owner は移行先の `POSTGRES_USER` にする

   ```bash
   docker compose exec -T postgres sh -c \
     'PGPASSWORD="$POSTGRES_PASSWORD" pg_restore --no-owner --role="$POSTGRES_USER" --single-transaction --exit-on-error -U "$POSTGRES_USER" -d goalgraph' < goalgraph.dump
   ```

5. 移行先で `schema.sql` を適用し、schema と `gg_app` の権限を最新にする（何度適用しても同じ結果になる）
6. クライアントの `.env.local`（`database` を使う Project では `.env.<database>.local`）の `GG_DB_HOST` など（「クライアント側」）を新しいホストに向け、`gg show` が移行前と同じ内容を返すことを確かめる
7. 移行元の DB は、確認が済むまで消さずに止めておく

dump には Goal Graph の全データが入る（秘密は含まないが、Issue との関連付けと Timeline の全文を含む）。dump ファイルを Git に入れない。

### Project を別の DB へ移す（1 Project だけ）

移行先に別の Project のデータがあり、DB ごとの移動（上の節）が使えないときに使う。`events.id` を移行先で付け直し、payload の参照も付け直す（規則の正本は [contract.md](contract.md) の「Project の移動」節）。権限は `gg_app` で足り、移行元の行は消さない。

前提: goal-graph リポジトリ直下に、移行元と移行先の env ファイル（`GG_DB_*`）がある。例では移行元が `.env.local`、移行先が `.env.lake.local`。

1. その Project で `/gg-ship` と `gg` を使う Session をすべて止める。他の Project は止めなくてよい（lock はその Project だけ）
2. 試し実行する。移行先に書き込んでから rollback し、件数を JSON で返す

   ```bash
   .venv/bin/python -m goalgraph.move --project my-app --to lake --dry-run
   ```

3. 本番実行する（`--dry-run` を外す）。`PROJECT_EXISTS` なら移行先に同じ `project_id` があるので、中身を確かめてから手で対処する
4. 作業対象リポジトリの `.goalgraph.toml` に `database = "lake"` を書いて commit する。この Project を使うマシンには `.env.lake.local` を置く
5. 作業対象リポジトリで `gg show` と `gg brief` が移行前と同じ Goal を返すことを確かめる（Event の id は変わる）
6. 確認が済んだら、移行元に残った行を schema 管理ロールで消す。`events` は追記専用の trigger があるので、同じ transaction の中で一時的に外す

   ```sql
   BEGIN;
   ALTER TABLE events DISABLE TRIGGER events_append_only;
   DELETE FROM events      WHERE project_id = 'my-app';
   DELETE FROM goal_issues WHERE project_id = 'my-app';
   DELETE FROM goal_edges  WHERE project_id = 'my-app';
   DELETE FROM goals       WHERE project_id = 'my-app';
   ALTER TABLE events ENABLE TRIGGER events_append_only;
   COMMIT;
   ```

handoff などの DB の外のファイルや、`message` の自由文に書いた Event の id は付け直されない。移行前に止めた Session の handoff は、移行後に Event の id を読み直してから使う。

## クライアント側（`gg` を使うマシン）

goal-graph リポジトリ直下に `.env.local` を置く（`.env.local.example` をコピーする。git 管理しない）。
`.claude/skills/gg-ship/bin/gg` はこのリポジトリの場所を `GG_TOOL_ROOT` で渡し、`gg` が env ファイルを読んで接続先を決める。
形式と解決順の正本は [contract.md](contract.md) の「接続先」節。

| 変数                | 値                                                        |
| ------------------- | --------------------------------------------------------- |
| `GG_DB_HOST` `GG_DB_PORT` | DB ホストとポート。`GG_DB_HOST` は証明書の SAN と一致させる |
| `GG_DB_NAME`        | `goalgraph`                                               |
| `GG_DB_USER` `GG_DB_PASSWORD` | `gg_app` と `GG_APP_PASSWORD`                   |
| `GG_DB_SSLMODE`     | `verify-full`（必須。サーバー証明書とホスト名を検証する） |
| `GG_DB_SSLROOTCERT` | サーバー証明書を発行した CA 証明書のパス                  |
| `GG_DB_CONNECT_TIMEOUT` | 接続タイムアウト秒                                    |
| `GG_DB_OPTIONS`     | 任意。libpq の options                                    |
| `GG_GITHUB_HOSTS`   | 任意。`gh` で Issue を取得してよい host（カンマ区切り。`github.com` と `GH_HOST` は常に許可） |
| `GG_ACTOR`          | 任意。Timeline に記録する actor（省略時は OS のユーザー名） |

- `GG_DB_*` は env ファイルからだけ読む。`gg` はプロセス内で `PG*` 環境変数を取り除いてから接続するので、別のツール用に shell や direnv が export した `PGHOST` などの影響を受けない
- `GG_GITHUB_HOSTS` `GG_ACTOR` は、既に設定されている環境変数があればそちらを使う
- `.env.local` には接続情報と上記の設定だけを書く。Project は作業対象リポジトリの `.goalgraph.toml` で決まり、環境変数では指定しない（`GG_PROJECT_ID` は読まない）

### Project ごとに別の DB を使う

作業対象リポジトリの `.goalgraph.toml` に接続先の名前を書く（秘密を含まない。commit するので各 worktree でも同じ DB になる）。

```toml
project_id = "my-app"
database = "lake"
```

goal-graph リポジトリ直下に `.env.lake.local` を置き、`GG_DB_*` だけを書く（形式は `.env.local` と同じ。git 管理しない）。
`database` を書いた Project はこのファイルの DB に接続し、`.env.local` の DB には繋がない。ファイルが無ければ `DATABASE_NOT_CONFIGURED` で止まる。
`GG_GITHUB_HOSTS` `GG_ACTOR` は `.env.local` のものを使う。

### `PG*` から `GG_DB_*` への移行（移行期間）

`.env.local` が `PG*` だけで `GG_DB_*` を含まない間は、従来どおり `PG*` で接続し、stderr に書き換えを促す警告を出す（この fallback は全クライアントの移行後に削除する。Issue #37）。
既に設定されている `PG*` 環境変数が `.env.local` より優先される従来の動きも、この fallback の間だけ残る。

各マシンの `.env.local` で、次のとおり KEY を書き換える（値はそのまま）。`PG*` と `GG_DB_*` を同じファイルに混ぜると `ENV_FILE_INVALID` になる。

| 旧 | 新 |
| -- | -- |
| `PGHOST` `PGPORT` | `GG_DB_HOST` `GG_DB_PORT` |
| `PGDATABASE` | `GG_DB_NAME` |
| `PGUSER` `PGPASSWORD` | `GG_DB_USER` `GG_DB_PASSWORD` |
| `PGSSLMODE` `PGSSLROOTCERT` | `GG_DB_SSLMODE` `GG_DB_SSLROOTCERT` |
| `PGCONNECT_TIMEOUT` | `GG_DB_CONNECT_TIMEOUT` |
| `PGOPTIONS` | `GG_DB_OPTIONS` |

書き換えた後、作業対象リポジトリで `gg show` が警告なしで移行前と同じ内容を返すことを確かめる。

## インストール（`/gg-ship` と `gg` を他のリポジトリから使う）

GOAL.md §17「Lightweight First」に従い、symlink を作ることをインストールとする。パッケージングや専用インストーラは使わない。
`bin/gg` は実体パスからこのリポジトリを解決して `.env.local` と `.venv` を使うので、コードと Skill の更新はこのリポジトリの `git pull` と `uv sync --frozen` だけで届く。

前提: このリポジトリで `uv sync --frozen` を済ませ、`.env.local` を置いてある（`database` を使う Project があれば `.env.<database>.local` も）。

張る symlink の正本は [deploy/symlinks.txt](../deploy/symlinks.txt)（1 行に、リポジトリ相対の source と `$HOME` 相対の target）。ここには行を写さない。helper を足すときは一覧に 1 行足す。

```bash
TOOL_ROOT=/absolute/path/to/goal-graph
# -f を付けない。既存のファイルや symlink があれば失敗し、上書きしない
# -n で既存の symlink を辿らない。無いと、既にあるディレクトリへの symlink（再インストール時の
# ~/.claude/skills/gg-view など）を辿り、リポジトリの中に自己参照の symlink を作ってしまう
grep -v -e '^#' -e '^$' "$TOOL_ROOT/deploy/symlinks.txt" | while read -r src dst; do
  mkdir -p "$(dirname "$HOME/$dst")"
  ln -sn "$TOOL_ROOT/$src" "$HOME/$dst"
done
```

`ln` が `File exists` で失敗したら、既存のものを確かめてから手で対処する。shell に `gg` という alias や関数（`git grep` など）があると、端末の `gg` はそちらが優先される。`type gg` で確かめ、`command gg` で呼ぶか alias を外す（Skill は `command gg` で呼ぶので影響を受けない）。`~/.local/bin` が `PATH` に無ければ、shell の設定に自分で追加する（自動では変更しない）。

インストール後の確認:

| 確認                                   | command と期待結果                                                     |
| -------------------------------------- | ---------------------------------------------------------------------- |
| symlink が切れていない                 | 一覧の各行で `test -e "$HOME/$dst"` が成功し、`readlink "$HOME/$dst"` が `$TOOL_ROOT/$src` を返す（上の `while read` の本体を置き換えて回す）。`command -v gg` が `~/.local/bin/gg` を返す |
| 端末から使える                         | `gg --version` が `gg <version>` を表示する                            |
| Claude Code から使える                 | 対象リポジトリで `/gg-ship` が補完に出る                                  |
| リポジトリごとに Project が選ばれる     | 2 つのリポジトリ、そのサブディレクトリ、Git worktree で `gg show` の `project_id` がそれぞれの `.goalgraph.toml` と一致する |

Skill からは `command gg` で呼ぶ（PATH の `~/.local/bin/gg`。`command` で alias を飛ばす。Claude Code は許可ルールの照合の前に `command` を取り除くので、ルールは `Bash(gg *)` と書ける）。

### 作業対象リポジトリの準備

1. Git root に `.goalgraph.toml` を置いて commit する（秘密を含まない。commit するので各 worktree にも入る）

   ```toml
   project_id = "my-app"
   # 推奨: この Project で扱う Issue の owner。書くと、それ以外の owner の Issue は関連付けも取得もしない
   github_owners = ["github.example.com/my-team"]
   ```

   `gg` は `git rev-parse --show-toplevel` の直下だけを見る。Git の外、または root に無ければ `PROJECT_NOT_CONFIGURED` で、親ディレクトリの別 Project へフォールバックしない。

2. 推奨: `.claude/settings.json` に、`/gg-ship` の子 Session と subagent が止まらずに進めるための許可を書く（自動では書き込まない）。許可しない操作は、`/gg-ship` が人間の判断待ちとして扱う。`wtrm` `git branch -d` `command rm -f` は `/gg-ship` の後片付け（helper による外部 Worktree、merge 済みの branch、herdr の brief と追加の指示のファイルを消す）に使う

   ```json
   {
     "permissions": {
       "allow": [
         "Bash(gh issue list:*)",
         "Bash(gh issue view:*)",
         "Bash(gh issue create:*)",
         "Bash(gh issue edit:*)",
         "Bash(gh issue comment:*)",
         "Bash(gh repo view:*)",
         "Bash(gh pr create:*)",
         "Bash(gh pr merge:*)",
         "Bash(wtrm *)",
         "Bash(git branch -d:*)",
         "Bash(command rm -f /tmp/ship-brief-*)",
        "Bash(git -C * merge --no-ff ship/*)",
         "mcp__ccd_session__start_session"
       ]
     }
   }
   ```

   `Bash(git -C * merge --no-ff ship/*)` は、PR を使わずローカルの既定の branch へ merge するリポジトリで、Mini Goal 担当の merge に使う。CLI の auto mode では、この rule が無いと分類器が「Merge Without Review」として拒否することがある。狭い allow rule に一致した操作は、auto mode でも分類器を通さずに許可される（[permission modes](https://code.claude.com/docs/en/permission-modes) の「The first matching step wins」）。rule はコマンド全体に一致したときだけ効くので、`/gg-ship` は変数・`cd`・`;`・`&&` を付けない 1 つのコマンドで merge する。

   Skill の `allowed-tools` は、Skill を起動した turn の間だけ効き、ユーザーが次のメッセージを送ると消える（[skills](https://code.claude.com/docs/en/skills) の `allowed-tools`）。`/gg-ship` は複数の turn にまたがるので、止まらずに進めたい操作はここに書く。`/gg-ship` の `gg`・`herdr`・`gg-ship-wait-child`・`gg-ship-pin-lead`・`gg-ship-cycle-lead` と `/gg-view` の `gg-view` はリポジトリによらず同じ形で呼ばれるので、ユーザーの `~/.claude/settings.json` に書く。どれも PATH の名前で呼ばれるので、ルールはマシンのホームディレクトリによらない（Bash の許可ルールでは `$HOME` も `~` も展開されないため、絶対パスで呼ぶとマシンごとにルールが要る）

   ```json
   {
     "permissions": {
       "allow": [
         "Bash(gg *)",
         "Bash(gg-ship-wait-child *)",
         "Bash(gg-ship-pin-lead)",
         "Bash(gg-ship-cycle-lead *)",
         "Bash(gg-view)",
         "Bash(gg-view *)",
         "Bash(herdr *)"
       ]
     }
   }
   ```

   `gh issue list` / `view`（既存 Issue を読む）、`gh issue create` / `edit` / `comment`（見つけた作業や直さなかった問題を Issue に残す）、`gh repo view`（Issue を使えるかの判定。使えなければ元のリポジトリの `.scratch/ship-findings/` に書く）も Skill の `allowed-tools` にあるが、subagent が読む場合に効くかを確かめていないので、ここにも書く。子 Session を起動する `mcp__ccd_session__start_session`（Claude Desktop）は Skill の `allowed-tools` にもあるが、組み込み MCP に Skill 側の許可が効くかを確かめていないので、ここにも書く。開始してよいかは、許可とは別に `/gg-ship` の `initiation` の規則で判断する。

   CLI で子 Session を使うときは、herdr（`brew install herdr`。0.9.5 で確認したコマンドに合わせている）の pane の中で `claude` を起動し、その中で `/gg-ship` を実行する。`herdr` の許可は、起動した turn では Skill の `allowed-tools`（`Bash(herdr *)`）が持ち、後の turn では上の `~/.claude/settings.json` の rule が持つ。herdr の外の CLI では、子 Session の代わりに subagent に任せる。

   旗振り役は [lead-handoff.md](../.claude/skills/gg-ship/references/lead-handoff.md) の区切りで、handoff → `/clear` → handoff の読み込みだけ → `/gg-ship` を自動実行する。`gg-ship-cycle-lead` は本人の pane で動く Claude Code に限定した 1 回の切替用 helper。herdr の公式 Claude integration が native `agent_session` と turn 完了時の `completion_seq` を報告できることが必要（[CLI reference](https://herdr.dev/docs/cli-reference/)、[Claude Code の clear event](https://code.claude.com/docs/en/hooks#sessionstart)）。確認不能なら clear しない。helper は DB に接続せず、子 Session も操作しない。

   helper 起動時に返る `status_path` と `log_path` は一時ファイル。エラー時は status と本人の画面を確認し、配信済みか不明な prompt を再送しない。実環境の確認は作業中の旗振り役ではなくテスト用の herdr pane で、handoff が保存され、native session が変わり、読み込みだけの turn を挟んで `/gg-ship` が再開することを確かめる。herdr 外の環境では保存後に手動再開を案内する。

3. 推奨: `.gitignore` に `.claude/worktrees/` を足す。新しい Worktree は `git-worktree` Skill の helper で `~/worktrees/<tool>/` 配下へ作る。root-mode.md の再利用・片付け規則に従う。native isolation は指定配置を保証できる場合だけ使う。古い `.claude/worktrees/` の WIP は削除・移動せず確認する。PR の merge を agent に任せるかは、そのリポジトリの規約として決める。
