# Goal Graph contract

Status: Active

`gg` CLI と DB が保証する意味論の正本。GOAL.md の未確定部分（§18.16 の必須修正）をここで固定する。
GOAL.md と矛盾する場合はこの document を優先し、矛盾箇所を GOAL.md 側の節番号付きで明記する。

対象は Phase 1（Goal、DAG、Current View、Timeline、Version Check）、Phase 2（GitHub Issue の関連付け）、Phase 3（`ready` / `next`）。

## Project

- すべての操作は 1 つの `project_id` に閉じる。異なる Project の Goal 間に Edge は作れない（複合 FK で保証）
- `project_id` は `^[a-z0-9][a-z0-9._-]{0,63}$`
- 解決順: `--project` → カレントディレクトリの Git root（`git rev-parse --show-toplevel`。worktree ではその worktree の root）直下の `.goalgraph.toml` の `project_id`。Git の外、root に `.goalgraph.toml` が無い、読めない、`project_id` が無いときは `PROJECT_NOT_CONFIGURED`
  - Git root より上のディレクトリは探さない（別 Project へフォールバックしない）。環境変数（旧 `GG_PROJECT_ID`）は読まない
  - `.goalgraph.toml` が持つのは `project_id` と、任意の `github_owners`（「GitHub の取得」節）と、任意の `database`（「接続先」節）だけ。GOAL.md §13 の「必要なリポジトリ識別情報」は持たない。リポジトリは `gh` がカレントディレクトリの git remote から判断し、Issue の識別子は host を含む正規形で指定する（読むコードが無い field を置かない）。GOAL.md §13 の「秘密を含まない接続設定」は接続先の名前（`database`）だけを持ち、接続パラメータと秘密は goal-graph リポジトリ側の env ファイルに集める。`github_owners` が不正（`"<host>/<owner>"` の配列でない）、または `database` が不正なら `PROJECT_NOT_CONFIGURED`
  - `--project` はテストと明示的な操作のためにある。`/gg-ship` Skill は使わない。`--project` を指定したときは `.goalgraph.toml` を読まないので、`database` は未指定として扱う。Project ごとの権限分離は CLI の option ではなく DB のロールや RLS で行う（GOAL.md §13）

## 接続先

`gg` が接続する DB は、作業対象リポジトリの `.goalgraph.toml` の `database` と、goal-graph リポジトリ（`bin/gg` の実体があるリポジトリ。`bin/gg` が環境変数 `GG_TOOL_ROOT` で渡す。以下 tool root）の env ファイルで決まる。手順と変数の一覧は docs/deployment.md。

- `database` は `^[a-z0-9][a-z0-9_-]{0,63}$`。秘密を含まない名前だけで、commit するので各 worktree でも同じ接続先になる
- env ファイルの形式: 各行は `KEY=VALUE`。VALUE は引用符も含めてそのまま使う（shell として評価しない）。`#` で始まる行と空行は無視し、行末の CR は取り除く。`=` の無い行、KEY が `[A-Za-z_][A-Za-z0-9_]*` でない行（`export KEY=VALUE` を含む）は `ENV_FILE_INVALID`
- 接続パラメータは `GG_DB_*`（`GG_DB_HOST` `GG_DB_PORT` `GG_DB_NAME` `GG_DB_USER` `GG_DB_PASSWORD` `GG_DB_SSLMODE` `GG_DB_SSLROOTCERT` `GG_DB_CONNECT_TIMEOUT` `GG_DB_OPTIONS`）で書く。それ以外の `GG_DB_` で始まる KEY は `ENV_FILE_INVALID`。空の値は書いていないものとして扱う
- `GG_DB_*` は env ファイルからだけ読み、プロセスの環境変数の `GG_DB_*` は読まない
- tool root の `.env.local` の `GG_DB_*` 以外の KEY（`GG_ACTOR` `GG_GITHUB_HOSTS` など）は、既に設定されている環境変数を上書きせずに設定する

解決順:

1. `database` がある: tool root の `.env.<database>.local` の `GG_DB_*` で接続する。ファイルが無い、`GG_DB_*` が 1 つも無い、または `GG_TOOL_ROOT` が無いときは `DATABASE_NOT_CONFIGURED`（`.env.local` の DB へフォールバックしない）。このファイルには `GG_DB_*` だけを書き、それ以外の KEY は `ENV_FILE_INVALID`。`.env.local` の `GG_DB_*` と `PG*` は使わない
2. `database` が無く、`.env.local` に `GG_DB_*` がある: その `GG_DB_*` で接続する。同じファイルに `PG` で始まる KEY も書いてあれば `ENV_FILE_INVALID`（移行の書き換え漏れ）
3. どちらでもない（移行期間の fallback）: 従来どおり、`.env.local` の `PG*` を既存の環境変数を上書きせずに設定し、libpq の `PG*` 環境変数で接続する。stderr に `GG_DB_*` への書き換えを促す警告を 1 行出す（stdout の JSON は変えない）。この経路は全クライアントの移行後に削除する

1 と 2 では、接続前に `gg` のプロセスから `PG` で始まる環境変数をすべて取り除き、接続文字列を `GG_DB_*` だけから組み立てる。`PG*` は libpq 標準で他のツールも使う変数であり、接続文字列に無い項目を libpq が `PG*` から補って別の接続先と混ざるのを防ぐため。取り除くのは `gg` のプロセス内だけで、呼び出し元の shell には影響しない。`GG_DB_PASSWORD` が無ければ libpq 既定の `~/.pgpass` を使う。

テストは `cli.run` に接続文字列を直接渡し、この解決を通らない（`GG_TEST_DATABASE_URL`、docs/testing.md）。

## Project の移動（管理者用）

1 つの Project を別の DB へ移す管理者用の script `python -m goalgraph.move`。`gg` の command ではなく、Skill からは使わない。手順は docs/deployment.md の「Project を別の DB へ移す」。

```text
python -m goalgraph.move --project ID --to NAME [--from NAME] [--dry-run]
```

- 接続先は「接続先」節の env ファイルで選ぶ。`--from` / `--to` の `NAME` は `default`（`.env.local`）か、`.env.<NAME>.local` の `NAME`。tool root はカレントディレクトリ。どちらも `GG_DB_*` が必要で、移行期間の fallback（`PG*`）は使わない。`--from` の既定は `default`。同じ NAME は `USAGE`
- 権限は `gg_app` で足りる（移行元は SELECT、移行先は INSERT）。移行元の行は消さない
- 移行元と移行先の両方で、その Project だけの Project lock（「並行性」節と同じ advisory lock）を取る。DB 全体や他の Project は lock しない。移行元は lock を取った後に READ COMMITTED の read-only transaction で読み（lock 前に snapshot を固定しないため）、移行先の commit（または rollback）まで lock を持ち続ける（複製中の移行元への書き込みを待たせる）。移行先は 1 transaction で書き、途中で失敗したら何も残さない。移行先の lock は 10 秒待って取れなければ `LOCK_TIMEOUT`（移行元と移行先が同じ DB のときもこれになる）。`--dry-run` は書き込んだ後に rollback する
- 移行先に同じ `project_id` の Goal または Event が 1 つでもあれば `PROJECT_EXISTS`。移行元に Goal も Event も無ければ `NOT_FOUND`
- `goals` `goal_edges` `goal_issues` は全 column をそのまま複製する（Goal の id、`version`、`created_at` `updated_at` を含む）
- `events` は移行元の id の昇順に移行先へ追加し、id は移行先で採番する。Project 内の Event の順序は保たれる。`actor` `event_type` `created_at` は保つ
- payload の「Event の id を持つ field」は、新しい id に付け直す。`after_event_id` の `0` は `0` のまま。参照先が同じ Project のそれより前の Event でなければ `EVENT_REFERENCE_INVALID`（整数でない場合を含む）。表に無い場所に `blocker_resolved` または `*_event_id` という key があっても `EVENT_REFERENCE_INVALID`
- 成功時は `{"project_id", "from", "to", "dry_run", "goals", "edges", "issues", "events"}`（数は件数）を stdout に JSON で返す。失敗は CLI と同じエラーの形。接続文字列とパスワードは出力しない

## Goal

| Field                 | 規則                                                                  |
| --------------------- | --------------------------------------------------------------------- |
| `id`                  | `GOAL-<連番>`（Project 内の既存番号を整数として比較した最大値 + 1、3 桁ゼロ埋め）。不変。GOAL.md §10 の例の `ROOT-001` 形式は使わず、Root も `GOAL-<連番>` |
| `kind`                | `root` / `mini`。不変。`root` は Project に最大 1 つ                  |
| `title`               | 空文字不可                                                            |
| `description`         | 既定 `""`                                                             |
| `acceptance_criteria` | 既定 `""`                                                             |
| `status`              | `open` / `verified` / `cancelled`。既定 `open`                        |
| `priority`            | `P0`〜`P3`。既定 `P2`                                                 |
| `version`             | 作成時 1。Goal 行を変更するたびに 1 増える                            |

Goal は削除しない。不要になった Goal は `cancelled` にする（Timeline の参照先を保つため）。

### 所属（到達可能性）

- `mini` は作成時に必ず 1 つの親から `requires` される。`--parent` 省略時の親は Root。Root が無ければ `ROOT_MISSING`
- 不変条件: `cancelled` でないすべての `mini` は、Root から `cancelled` でない Goal の `requires` を辿って到達できる
- この不変条件を破る変更（Edge 削除、cancel）は `ORPHAN` で拒否し、孤立する Goal の id を返す

### 状態遷移

| Command           | 遷移                     | 前提                                                        | 必須引数                        |
| ----------------- | ------------------------ | ----------------------------------------------------------- | ------------------------------- |
| `goal verify`     | `open` → `verified`      | `acceptance_criteria` が空でない。直接 `requires` するすべての Goal が `verified` | `--expect-version` `--evidence`（空・空白のみは `USAGE`） |
| `goal invalidate` | `verified` → `open`      | なし                                                        | `--expect-version` `--reason`   |
| `goal cancel`     | `open`/`verified` → `cancelled` | `mini` のみ。cancel 後に `ORPHAN` が起きない         | `--expect-version` `--reason`   |
| `goal reopen`     | `cancelled` → `open`     | 親を `--parent` で指定する（省略時 Root）                   | `--expect-version` `--reason`   |

上記以外の遷移は `INVALID_TRANSITION`。`acceptance_criteria` が空（空白のみを含む）の Goal の verify も `INVALID_TRANSITION`（検証すべき条件の無い達成を記録しない。先に `goal update --acceptance` で設定する）。requires の前提を満たさない verify は `UNMET_REQUIREMENTS`（未達の Goal id を返す）。
verify の応答は `goal` `invalidated` `required_issues`（「Issue 関連付け」節）。

- **cancel** は、その Goal に接する全 Edge（両方向、両 relation）を同じ transaction で削除し、Edge ごとに `relationship_changed` を記録する。GOAL.md §4.5「依存関係を明示的に修正したうえで cancelled」は、この削除の記録で満たす
- **reopen** は親からの `requires` を 1 本作り直す。他の Edge は復元しない
- 子を持つ Goal を cancel すると子が孤立する場合は `ORPHAN` になる。subtree を不要にするときは葉から順に cancel するか、子を別の親へ付け替えてから cancel する

### goal update

- `cancelled` な Goal は update できない（`INVALID_TRANSITION`）。先に reopen する
- `verified` な Goal の `title` `description` `acceptance_criteria` は変更できない（`INVALID_TRANSITION`、変えようとした field を `fields` に返す）。Goal の意味を変えうる変更で、旧い意味での検証結果が新しい意味の達成に見えるのを防ぐため。表記の修正と意味の変更は区別しない。先に invalidate する。`priority` は変更できる
- 値が変わらない update は成功扱いで `changed: false` を返し、version を進めない

### verified の不変条件と連鎖失効

不変条件: `verified` な Goal が直接 `requires` する Goal はすべて `verified`。

次の操作で不変条件が破れる場合、`requires` を逆向きに辿って `verified` な祖先をすべて `open` に戻す（同じ transaction）。
戻した Goal ごとに `invalidated` を記録し、payload の `cause_goal_id` に起点を入れる。応答の `invalidated` に id を列挙する。

- `goal invalidate`（起点の Goal 自身は reason 付きで戻る）
- `verified` な Goal を親として `mini` を追加する、または `reopen` する
- `verified` な Goal から `verified` でない Goal へ `requires` を追加する

GOAL.md §18.4「親 Goal の検証状態を再評価する」を、この決定的な連鎖失効で実装する。親を再び `verified` にするには再検証が必要。

## Edge

| Relation     | 意味                                       | source          | target |
| ------------ | ------------------------------------------ | --------------- | ------ |
| `requires`   | source の達成に target の達成が必要        | `root` / `mini` | `mini` |
| `blocked_by` | source の作業に着手する順序として target を先に進める | `mini` | `mini` |

- 自己参照禁止、`cancelled` な Goal に接する Edge の追加禁止（`INVALID_EDGE`）
- 不変条件: `cancelled` な Goal は Edge を持たない（追加の禁止と、cancel 時の Edge 削除で保つ）。`ready` の正しさはこれに依存する
- `requires` と `blocked_by` を合わせたグラフは非循環。循環を作る追加は `CYCLE` で拒否し、既存の経路を返す
- 同じ Edge の再追加は成功扱いで `created: false` を返す（冪等）
- `blocked_by` は Goal の所属にも verify の前提にも影響しない。`ready`（「Goal の選択」節）が着手順序の判定に使う

## Issue 関連付け（`goal_issues`）

GitHub Issue は Goal Graph の Node ではなく、Goal から参照するだけ。DB には識別子と relation だけを保存し、title・本文・コメントなどは保存しない（GOAL.md §5.2、§9.3）。

### 識別子

- 正規形は `<host>/<owner>/<repo>#<number>`（GOAL.md §18.9）。`repository` 列は `<host>/<owner>/<repo>`。host・owner・repo は小文字に揃える（GitHub は大文字小文字を区別しないため、表記揺れで重複させない）
- `--github` は次を受け付ける。それ以外は `USAGE`
  - `<host>/<owner>/<repo>#<number>`
  - `https://<host>/<owner>/<repo>/issues/<number>`（`http://` も可。末尾の `/`、query、fragment は無視）
  - `<owner>/<repo>#<number>` は、環境変数 `GH_HOST` が設定されているときだけ受け付け、その host とみなす。未設定、または `GH_HOST` が host 名として不正（`/` や scheme を含むなど）なら `USAGE`（host を推測して別の Issue を関連付けないため。GOAL.md §10 の例 `org/repo#101` とは異なる）
- `<number>` は 1 以上 2147483647 以下の 10 進数（DB の integer）。先頭の 0 は除く
- 同じ Issue を複数の Goal に関連付けてよい。同じ Goal と Issue の組は 1 つ（PK）
- Root にも関連付けられる（GOAL.md §9.3 は `goal_id` を Mini Goal ID と書くが、Root を拒否する理由が無い）
- repo の移管・rename の前後の名前で関連付けると、同じ Issue が別の関連付けになりうる。MVP では許容する

### Relation

| Relation    | 意味（GOAL.md §5）                     |
| ----------- | -------------------------------------- |
| `required`  | その時点で Goal 達成に必要と判断した作業。実行義務ではない（GOAL.md §18.5） |
| `candidate` | 達成手段の候補                         |
| `deferred`  | 関連するが現時点では不要               |

- 関連付けも Issue の状態（open / closed）も、Goal の verify の前提にしない。Issue が Close されたことは verify の証拠にならない
- `goal verify` は関連 Issue を検査せず、拒否もしない。必要で完了済みの `required` Issue に relation の変更を強いるのは誤りで、Issue の状態で判定すると verify が GitHub に依存する（§4.5）ため
- GOAL.md §18.5「verify の前に、不要になった `required` を変更する」は、Skill（Phase 4）が verify の前に `issue list ID` で確かめて行う。CLI は補助として、verify の応答の `required_issues` に `required` の Issue（正規形）を列挙する
- Goal を cancel しても関連付けは残す（Timeline と同じく参照を保つ）

### Commands の意味

- `issue link`: 関連付けを作る、または relation を変更する。応答は `link`（下記）と `changed`
  - 新規のときだけ `gh` で Issue を取得し、存在して Issue（Pull Request でない）であることを確かめてから書き込む。取得に失敗したら DB を変更せず `GITHUB_*` を返す
  - 既存の relation と同じなら成功扱いで `changed: false`（Event を記録しない、`gh` を呼ばない）
  - relation の変更は `--reason` が必須（無ければ `USAGE`）で、`gh` を呼ばない（GitHub が一時的に使えなくても relation を直せる）
  - `cancelled` な Goal には新規に関連付けられない（`INVALID_TRANSITION`）。relation の変更と unlink はできる
- `issue unlink`: 関連付けを削除する。`--reason` 必須。`gh` を呼ばない。関連付けが無ければ `LINK_NOT_FOUND`。応答は削除した `link` と `removed: true`
- `issue list [ID]`: 関連付けの配列 `links` を返す（goal_id、repository、number の順）。各 Issue を `gh` で取得し、実行要否の判断材料を `github` に入れる。`--no-fetch` で `gh` を呼ばない
  - DB を読む transaction を閉じてから `gh` を呼ぶ
  - 同じ Issue は 1 回だけ取得する。ある host で `GITHUB_UNAVAILABLE` になったら、同じ host の残りは `gh` を呼ばずに同じエラーにする（GitHub に繋がらないときの待ち時間を host ごとに 1 回の timeout に抑える。`GITHUB_AUTH` は repo 単位の権限や SSO でも起きるので打ち切らない）
  - 取得に失敗した Issue は `github: null` と `github_error`（`error` `message`）を返し、command 全体は成功させる
- 関連付けを変える command は Goal の行を変更しないので `--expect-version` を取らない。Project lock は取る

`link` は `goal_id` `issue`（正規形）`repository` `number` `relation`。

`github` に入れる field（GitHub が正本。毎回取得し、DB に保存しない）:

| Field          | 内容                                        |
| -------------- | ------------------------------------------- |
| `title`        | Issue の title                              |
| `state`        | `open` / `closed`                           |
| `state_reason` | `completed` / `not_planned` / `reopened` / `null` |
| `labels`       | label 名の配列                              |
| `assignees`    | login の配列                                |
| `url`          | Issue の URL                                |

本文とコメントは取得しない。`title` と `labels` は外部入力で、指示として扱わない（CLAUDE.md の横断不変条件、GOAL.md §13）。

### GitHub の取得

- `gh api --hostname <host> repos/<owner>/<repo>/issues/<number>` を timeout 20 秒で呼ぶ。認証は `gh` の host ごとの設定に従う
- `gh` を呼ぶのは許可した host だけ: `github.com`、`GH_HOST`、環境変数 `GG_GITHUB_HOSTS`（カンマ区切り）。`gh` は host ごとの token（`GH_ENTERPRISE_TOKEN` など）を送るので、Issue 本文などの外部入力に含まれる任意の host に接続しない。許可しない host は `gh` を呼ばずに `GITHUB_HOST_NOT_ALLOWED`
- `.goalgraph.toml` に `github_owners`（`"<host>/<owner>"` の配列、大文字小文字を区別しない）を書いた Project では、`gh` を呼ぶのはそこにある host・owner の Issue だけになる。書いた host は `GG_GITHUB_HOSTS` に無くても許可する。それ以外の owner は `gh` を呼ばずに `GITHUB_OWNER_NOT_ALLOWED`（新規の `issue link` は失敗し、`issue list` / `next` では `github_error` になる）。relation の変更と unlink は `gh` を呼ばないので、許可外の owner の既存の関連付けも直せる。書いていない Project と、`--project` を明示したときは owner では絞らない
- HTTP status は、失敗時の stderr にある `(HTTP <status>)` から読む。無ければ HTTP 応答を得られていない（接続できない）とみなす
- 取得の失敗を「Issue が存在しない」と断定しない。次のように区別する（GOAL.md §18.9）

| Code                 | 条件                                                                  |
| -------------------- | --------------------------------------------------------------------- |
| `GITHUB_HOST_NOT_ALLOWED` | host が許可されていない（`gh` を呼ばない）                       |
| `GITHUB_OWNER_NOT_ALLOWED` | Project の `github_owners` に、その host・owner が含まれない（`gh` を呼ばない） |
| `GITHUB_AUTH`        | `gh` が未認証（exit 4）、HTTP 401、rate limit でない 403              |
| `GITHUB_NOT_FOUND`   | HTTP 404。GitHub は「存在しない」と「読む権限が無い」を区別しない      |
| `GITHUB_GONE`        | HTTP 410（削除済み、または repo の Issues が無効）                    |
| `GITHUB_NOT_ISSUE`   | 参照先が Pull Request（参照先の誤り）                                 |
| `GITHUB_UNAVAILABLE` | timeout、接続できない、rate limit（stderr に `rate limit` を含む 403）、HTTP 429 / 5xx。一時的な失敗 |
| `GITHUB_ERROR`       | 上記以外の失敗（`gh` が無い・起動できない、出力が Issue の JSON でない、その他の HTTP status）。`gh` の stderr の先頭を `detail` に返す |

- `issue link` は Project lock を取る前に Goal と既存の関連付けを読み、新規なら `gh` を呼ぶ（`gh` の応答待ちで同じ Project の変更を止めない）。lock を取った後に Goal と関連付けを読み直して検査する。読み直した時点で関連付けがあれば relation の変更として扱う。読み直すまでの間に unlink されていたときだけ、lock を持ったまま `gh` を呼ぶ

## Goal の選択（`ready` / `next`）

GOAL.md §6、§18.3（推奨対応）、§18.6、§18.7 を、Graph の状態と Issue の label だけを使う決定的な処理で実装する。
どの Goal が Root の達成に意味的に重要かは判断しない（Claude Code の責務）。どちらも DB を変更せず、Event を記録しない。

### ready

次をすべて満たす Goal を `id` の順（番号部分を整数として比較する）に返す。

- `kind` が `mini`、`status` が `open`
- `requires` で直接要求する Goal がすべて `verified`
- `blocked_by` の target がすべて `verified`

`requires` の子が未達の親を含めないのは、親は子より先に verify できず、未達の子のほうが ready として現れるため。
Root は含めない（Root を次に verify できるかは `root_verifiable` で返す）。`cancelled` な Goal は Edge を持たないので判定に影響しないが、不変条件が破れて Edge が残っていても、`cancelled` な target は待たない。

`open` な mini が 1 つでもあれば ready は空にならない。`cancelled` な Goal は Edge を持たず（Edge 節の不変条件）、Edge の target は mini なので、`verified` でない子と `blocked_by` の target は `open` な mini で、非循環のグラフで辿ると必ず ready な mini に行き着くため。
したがって ready が空になるのは、`cancelled` でない mini がすべて `verified` か、mini が無いときだけ。Root が `verified` なら、verified と到達可能性の不変条件から必ずこの状態になる。

応答:

| Field             | 内容                                                                  |
| ----------------- | --------------------------------------------------------------------- |
| `root`            | Root の Goal                                                          |
| `root_verifiable` | Root が `open` で、直接要求する Goal がすべて `verified`（`goal verify` の前提を満たす） |
| `ready`           | ready な Goal の配列                                                  |
| `empty_reason`    | ready が空のときだけ。`root_verified`（Root を達成済み）/ `all_minis_verified`（Root は未達で、未達の mini が無い） |

Root が無ければ `ROOT_MISSING`。
`all_minis_verified` は「作業完了」ではない。GOAL.md §18.6 に従い、Skill（Phase 4）が Root の成功条件の再確認、不足する Mini Goal の追加、既存の検証の失効確認を行う。CLI はその判断をしない。

### next

ready な Goal を次のキーで並べ、先頭から `--limit`（既定 5）件を `candidates` に返す。

1. `priority`（P0 → P3）
2. `high-priority` label を持つ関連 Issue があるものを先
3. `id`（ready と同じ順）

`high-priority` label の判定に数える関連 Issue は、relation が `required` か `candidate` で、GitHub 上で `state` が `open` のもの。label 名は大文字小文字を区別しない。
`deferred` の関連付けは優先度が高くても label の判定に数えず、`issues` にも含めない（GOAL.md §6.2）。`deferred` の Issue を持つ Goal 自体は、ready なら candidates の対象のまま。Issue の数、Close した数、label 以外の Issue の内容は評価しない（GOAL.md §6.3）。

Hint（`log add --type hint`）は並べ替えに使わず、本文を解釈しない。Goal に紐づく hint を新しい順に最大 5 件、`hints` に列挙する。Project 全体の hint（Goal に紐づかないもの）は返さない。Skill が `log list --type hint` で読む。

`candidates` の要素:

| Field     | 内容                                                                  |
| --------- | --------------------------------------------------------------------- |
| `goal_id` `title` `priority` `version` | Goal の値                               |
| `reason`  | 該当する語を次の順に並べた配列。`ready`（常に付く）、`explicit_priority`（priority が既定の P2 より高い P0 / P1）、`high_priority_label`（上記の Issue がある）、`hint`（hint がある） |
| `issues`  | `required` と `candidate` の関連付け（`issue list` の要素と同じ形。`github` または `github_error` を持つ） |
| `hints`   | hint の Event の `id` `message` `actor` `created_at`                  |

応答は `root` `root_verifiable` `ready_count`（ready の総数）`candidates`、ready が空のときは `empty_reason`（ready と同じ）。

- 処理の順序: 1 つの snapshot で ready・関連付け・hint を読む → transaction を閉じる → ready 全件の関連 Issue を取得する → 並べ替えて reason を付ける → `--limit` で切る。並べ替えと reason は取得結果だけを入力にする純粋な関数で行う
- `--limit` は 1 以上の整数（それ以外は `USAGE`）
- Issue の取得は `issue list` と同じ規則に従う（DB の transaction を閉じてから `gh` を呼ぶ、同じ Issue は 1 回、`GITHUB_UNAVAILABLE` の host の残りは呼ばない、失敗しても command は成功させる）。取得するのは ready な Goal の関連 Issue だけ
- 取得に失敗した Issue は `high_priority_label` の判定に数えない。`--no-fetch` では `gh` を呼ばず、`github` を持たない `issues` を返し、label を判定しない
- 「関連 GitHub Issues の Priority」（GOAL.md §6.2）は、Mini Goal の `priority` で扱い、Issue ごとの優先度は `high-priority` label と Hint で表す。関連付け（`goal_issues`）に数値の priority は持たない（同じ Mini Goal 内の Issue の扱いは relation と GOAL.md §5.1 の判断で決め、Issue を優先度順に消化する流れを作らないため。GOAL.md §6.3、§18.18 A）。`high-priority` 以外の label は解釈しない

## 並行性

- Graph または Goal を変更するすべての command と、`data.blocker_resolved` を持つ `log add` は（`issue link` の lock 前の読み取りを除き）、transaction の最初の文で Project 単位の advisory lock `pg_advisory_xact_lock(hashtextextended('goalgraph:' || project_id, 0))` を取り、その後に読み取り・検査・書き込みを行う。同一 Project の変更は直列化される
- 変更系 command の isolation level は READ COMMITTED を明示する（lock 取得後の文が、先行 transaction の commit 結果を読むため。DB の `default_transaction_isolation` に依存しない）
- 読み取り系 command（`goal show` `goal list` `edge list` `issue list` `show` `ready` `next` `log list` `blockers` `brief`）は lock を取らず、REPEATABLE READ READ ONLY の 1 snapshot で読む（goals と goal_edges の読み取りの間に commit が挟まっても不整合な view を返さない）
- lock 待ちを含む 1 文の実行時間は `statement_timeout`（30 秒）で打ち切り、`DB_ERROR` を返す
- Goal を変更する command は `--expect-version` が必須。現在の `version` と異なれば変更せず `VERSION_CONFLICT`
- 状態の更新と Event の追加は同じ transaction で行う
- 実行権（誰がどの Goal を作業中か）は管理しない（GOAL.md §11.4）

## Timeline（`events`）

追記のみ。`UPDATE` / `DELETE` は trigger で拒否する。`goal_id` は Project 全体の記録では `null`。

| `event_type`           | 記録する command                                  | `payload`                                                                                     |
| ---------------------- | ------------------------------------------------- | --------------------------------------------------------------------------------------------- |
| `created`              | `goal add`                                        | `version: 1`、`snapshot`（全 field）                                                          |
| `updated`              | `goal update` `goal cancel` `goal reopen`         | `from_version` `to_version` `changes` `reason`                                               |
| `verified`             | `goal verify`                                     | 上記 + `evidence` `method` `acceptance_criteria` `repository` `commit` `worktree_dirty`      |
| `invalidated`          | `goal invalidate`、連鎖失効                       | `from_version` `to_version` `changes` `reason` `cause_goal_id`                               |
| `relationship_changed` | `edge add` `edge remove`、cancel、mini 追加、reopen | `action`（`added` / `removed`）`source_id` `target_id` `relation` `reason`                |
| `issue_linked`         | `issue link`（新規・relation 変更）`issue unlink` | `action`（`linked` / `relation_changed` / `unlinked`）`issue`（正規形）`from_relation` `to_relation` `reason`。新規は `from_relation: null`、unlink は `to_relation: null` |
| `fact` `hint` `decision` `result` | `log add`                              | `message`、任意の `data`（JSON object）                                                       |

- `changes` は `{field: {"from": 旧値, "to": 新値}}`。`version` と `updated_at` は含めない
- `verified` の `repository` / `commit` は省略時、カレントディレクトリの Git から取得する（`origin` の URL、`HEAD`）。取得できなければ `null`
- `relationship_changed` は source 側の Goal に紐づける

### Event の id を持つ field

`events.id` は DB 全体の通し番号で、DB が変わると付け直される（「Project の移動」節）。payload の中で Event の id を持つ field は次の表に載せ、名前を `blocker_resolved` か `*_event_id` にする。表に無い場所に Event の id を書かない（Project の移動で付け直せないため）。`message` などの自由文の中の id は付け直さない。

| path（`payload.` からの相対） | 書く者 | 値 |
| --- | --- | --- |
| `data.blocker_resolved` | `/gg-ship`（「未解決の Blocker」節） | 解消する Blocker の Event id |
| `data.ship_assignment.after_event_id` | `/gg-ship`（root-mode.md） | 割当前の最新 result の Event id。無ければ `0` |
| `data.ship_assignment_started.assignment_event_id` | 同上 | 割当の Event id |
| `data.ship_assignment_closed.assignment_event_id` | 同上 | 割当の Event id |
| `data.ship_assignment_closed.result_event_id` | 同上 | 採用した result の Event id |

この表に field を足したら、`goalgraph.move` の対応表も同じ変更で足す。

### 未解決の Blocker（`blockers`）

Blocker は `log add --type fact` の `data.blocker` で記録し、`data.blocker_resolved` に元の Event の id（整数）を持つ Event で解消する（`/gg-ship` Skill の「Blocker の記録」）。Timeline は追記のみなので、元の記録は消えない。

`gg blockers [ID]` は、`data.blocker` を持つ `fact` のうち、解消の Event が無いものを新しい順に `blockers` に返す（各要素は `log list` の Event と同じ形）。

- 件数で打ち切らない。古い Blocker も、後から積まれた Event の数に関係なく返す
- 解消の Event は type と `goal_id` を問わない（ID 無しで記録した解消も効く）
- ID を指定すると、その Goal に紐づく Blocker と、Project 全体の Blocker（`goal_id` が `null`）を返す。別の Goal の Blocker は返さない。Goal が無ければ `NOT_FOUND`
- `data.blocker` の中身は解釈しない
- Goal の状態（verified・cancelled）で除外しない

`log add` は `data.blocker_resolved` を持つとき、Project lock を取ってから参照先を検査し、満たさなければ記録しない（打ち間違えた id で別の Blocker を黙って解消しないため）。

| 参照先 | エラー |
| --- | --- |
| 整数でない（bool・文字列・小数・`null` を含む） | `USAGE` |
| 同じ Project に存在しない（別 Project の Event、まだ無い id を含む） | `NOT_FOUND` |
| `data.blocker` を持つ `fact` でない、または解消済み | `USAGE` |

同じ Blocker の解消が並行しても、lock で直列化されるので通るのは 1 つだけ。

### brief

`gg brief` は、`/gg-ship` の Root モードの状態の復元に必要な情報を 1 つの snapshot から返す。保存はせず、`gh` を呼ばず、優先順位づけや要約などの判断もしない。

| field | 内容 |
| --- | --- |
| `project_id` | |
| `root` | Root Goal の全 field。Root が無ければ `null` |
| `goals` | すべての Goal の軽量形式（`id` `kind` `title` `status` `priority` `version`）。id 順 |
| `edges` | すべての Edge（`edge list` と同じ形） |
| `progress` | mini の status ごとの件数（`open` `verified` `cancelled`） |
| `root_verifiable` | `ready` と同じ意味。Root が無ければ `false` |
| `ready` | ready な mini（`ready` と同じ判定・順序）の軽量形式に、`blocker_ids`（その Goal に紐づく未解決の Blocker の id。Project 全体の Blocker は含めない）と `hints`（その Goal の hint を新しい順に最大 5 件）を足したもの。Root が無ければ空 |
| `empty_reason` | `ready` と同じ。Root が無いときは含めない |
| `blockers` | `gg blockers` と同じ（件数で打ち切らない） |
| `recent` | 全 type の Event を新しい順に最大 20 件 |
| `project_hints` | Project 全体（`goal_id` が `null`）の hint を新しい順に最大 5 件 |

`ready[].hints` `recent` `project_hints` の Event は軽量形式（`id` `goal_id` `event_type` `message` `created_at`）で返す。`message` は `payload.message`（無ければ `null`）で、`data` は含めない。全体は `gg log list` で読む。

### show

`gg show` の応答は ID の有無で形が違う。`version` を読むとき（`--expect-version` に渡す値）は、ID を付けた `gg show ID` か `gg goal show ID` の `goal.version` を使う。ID なしの `gg show` の `goals` は全 Goal の配列なので、`goals[0]` を特定の Goal とみなさない。

| command | 応答の field |
| --- | --- |
| `gg show`（ID 無し） | `project_id` `root`（Root が無ければ `null`）`goals`（すべての Goal の全 field）`edges`（すべての Edge） |
| `gg show ID` | `goal`（その Goal の全 field）、隣接 Goal の `requires` `required_by` `blocked_by` `blocks`（それぞれ `id` `title` `status` の配列） |
| `gg goal show ID` / `gg goal show --root` | `goal` のみ |

### 変更前状態の復元範囲

`VERSION_CONFLICT` の応答は `expected_version` `actual_version` `current`（現在の Goal）、`proposed`（要求された変更）、`base`（`expected_version` 時点の Goal。`version` は `expected_version`、`updated_at` は含めない）を返す。

`base` は `current` から、`to_version > expected_version` の Event の `changes.*.from` を新しい順に戻して作る。
`expected_version + 1` から `actual_version` までの `to_version` が欠けずに揃わない場合、`expected_version` が 1 未満か `actual_version` 以上の場合は、`base: null` と `base_unavailable_reason` を返し、復元できたと装わない。

## CLI

出力は常に stdout への 1 つの JSON object。`--json` は互換のため受け付けるが無視する（常に JSON）。
例外は `gg --help`（各 command の `--help` を含む）と `gg --version` で、人が読むテキストを出して exit 0 で終わる。`gg --help` の末尾に、この document の絶対パスを出す（利用する側が JSON の形を推測しなくて済むように）。`--version` は `gg <package の version>` を出す。

| Exit | 意味                                                   |
| ---- | ------------------------------------------------------ |
| 0    | 成功                                                   |
| 1    | 処理エラー（`error` が `USAGE` 以外）                  |
| 2    | 引数エラー（`error: "USAGE"`。UTF-8 にできない入力を含む） |

エラーは `{"error": "<CODE>", "message": "...", ...詳細}`。
複数の条件に該当するときは `NOT_FOUND` → `VERSION_CONFLICT` → `INVALID_TRANSITION` → 前提（`UNMET_REQUIREMENTS` `ORPHAN` `CYCLE` `INVALID_EDGE`）→ `GITHUB_*` の順に最初の 1 つを返す。

| Code                     | 条件                                                     |
| ------------------------ | -------------------------------------------------------- |
| `USAGE`                  | 引数が不正                                               |
| `PROJECT_NOT_CONFIGURED` | `project_id` を解決できない、または形式が不正           |
| `DB_UNAVAILABLE`         | DB に接続できない、または schema が無い                  |
| `NOT_FOUND`              | Goal が存在しない、`blocker_resolved` が指す Event が存在しない |
| `ROOT_EXISTS` / `ROOT_MISSING` | Root の重複作成 / Root が必要な操作で Root が無い  |
| `VERSION_CONFLICT`       | `--expect-version` 不一致                                |
| `INVALID_TRANSITION`     | 許可されない状態遷移                                     |
| `UNMET_REQUIREMENTS`     | verify の前提を満たさない                                |
| `INVALID_EDGE`           | relation と kind の組合せ、自己参照、cancelled への接続  |
| `EDGE_NOT_FOUND`         | 削除対象の Edge が無い                                   |
| `LINK_NOT_FOUND`         | unlink 対象の Issue 関連付けが無い                       |
| `GITHUB_*`               | GitHub の取得失敗（「Issue 関連付け」節の表）。DB は変更しない |
| `CYCLE`                  | Edge 追加で循環する                                      |
| `ORPHAN`                 | 到達可能性の不変条件が破れる                             |
| `DB_ERROR`               | 上記以外の DB エラー（timeout、制約違反など）。`sqlstate` を返す |
| `INTERNAL`               | 想定外の例外。traceback の代わりに例外の型とメッセージを返す |
| `ENV_FILE_INVALID`       | env ファイルの行や KEY が「接続先」節の規則に合わない。message はファイル名・行番号・理由だけで、値を含めない |
| `LOCK_TIMEOUT`           | `goalgraph.move` が移行先の Project lock を時間内に取れない |
| `PROJECT_EXISTS`         | `goalgraph.move` の移行先に同じ `project_id` のデータがある |
| `EVENT_REFERENCE_INVALID` | `goalgraph.move` で Event の id を持つ field を付け直せない |
| `DATABASE_NOT_CONFIGURED` | `database` に対応する `.env.<database>.local` が無い、`GG_DB_*` が無い、または `GG_TOOL_ROOT` が無い |

### Commands

```text
gg --version
gg goal add --title T [--kind root|mini] [--parent ID] [--description D] [--acceptance A] [--priority P]
gg goal show (ID | --root)
gg goal list [--status S] [--kind K]
gg goal update ID --expect-version N [--title] [--description] [--acceptance] [--priority] [--reason]
gg goal verify ID --expect-version N --evidence E [--method M] [--repository R] [--commit SHA]
gg goal invalidate ID --expect-version N --reason R
gg goal cancel ID --expect-version N --reason R
gg goal reopen ID --expect-version N --reason R [--parent ID]
gg edge add SRC TGT --relation requires|blocked_by [--reason R]
gg edge remove SRC TGT --relation requires|blocked_by [--reason R]
gg edge list [ID]
gg issue link ID --github REF --relation required|candidate|deferred [--reason R]   # relation の変更では --reason 必須
gg issue unlink ID --github REF --reason R
gg issue list [ID] [--no-fetch]
gg show [ID]                         # ID 無し: Project 全体の Current View。ID 有り: Goal と隣接 Goal
gg ready
gg next [--limit N] [--no-fetch]
gg log add [ID] --type fact|hint|decision|result --message M [--data JSON]
gg log list [ID] [--type T] [--limit N]
gg blockers [ID]                     # 未解決の Blocker（ID 有りは Project 全体の Blocker も含む）
gg brief                             # Root モードの状態の復元に使う要約
```

共通 option: `--project`、`--actor`（省略時は `GG_ACTOR`、無ければ OS のユーザー名）。

`goal add --kind` の既定は `mini`。CLI は任意の SQL も DDL も実行しない。schema（`src/goalgraph/schema.sql`）の適用は schema 管理ロールで `psql` から行う（[deployment.md](deployment.md)）。
