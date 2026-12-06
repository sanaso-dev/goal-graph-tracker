# 子 Session（herdr）

herdr の中（`HERDR_ENV=1`）の CLI で、旗振り役が子 Session を起動・待機・片付けする手順と、復元のときに行うこと。いつ子 Session にするか、同時に最大 10、brief、結果を DB で受け取ること、使い捨てにすることは SKILL.md と root-mode.md が正本。文中の `gg` は SKILL.md と同じく `command gg` で呼ぶ。`gg-ship-pin-lead`・`gg-ship-wait-child` は Skill の `bin/` の script で、PATH の名前で呼ぶ（インストールで `~/.local/bin` に symlink する。goal-graph の docs/deployment.md）。名前で呼ぶのは、許可のルールをマシンのホームディレクトリに依存させないため。

親 workspace に担当ごとの tab を作る（workspace を増やさず、pane を分割しない）。ID は応答から読む。既存の user Session、無関係な tab・pane、server を操作しない。

**子 Session は、旗振り役と同じ herdr の session の中だけで起動する。** herdr は `HERDR_SOCKET_PATH`・`HERDR_SESSION` が指す session に送り、どちらも無ければ黙って `default` session に送る。workspace・tab・pane の ID（`w1` など）は session ごとに振られ、別 session と重なる。環境変数が別の pane のもの（起動元の shell の環境の引き継ぎなど）だと、ID が一致して見えても別 session を操作する。実際に jinzai の旗振り役が起動した子 Session が `default` session（別リポジトリの workspace）に作られた。`HERDR_SESSION` が空なのは `default` session では正常なので、空かどうかでは判定しない。
- 最初の herdr 操作の前に（復元のたびに）`herdr pane get "$HERDR_PANE_ID"` を実行し、`cwd` が自分の作業ディレクトリ（このリポジトリ）であることを確かめる。違えば、環境変数が別の session・pane を指しているので、herdr の操作を一切せず、ユーザーに伝えて止まる。ユーザーが `herdr session list` で正しい session を特定したら、その名前をこの Session の間だけ明示して使う
- `HERDR_SESSION` が空でないときは、herdr のコマンドを `herdr --session "$HERDR_SESSION" <command> ...` の形で呼ぶ（空のときは `--session` を付けない。空の名前はエラーになる）。`--machine`・`--remote` は付けない
- `herdr workspace create`、`herdr worktree ...`、`herdr session ...`（`session list` はユーザーに頼む以外では使わない）は使わない。Worktree は root-mode.md の helper で準備・再利用する
- `herdr agent start` の `--pane` は、`tab create` の応答の `root_pane.pane_id` だけを使う
- 以下の例は `--session` を省略して書いてあるが、必要なときは付ける。`gg-ship-wait-child` は環境変数を継承するので、herdr の外から（`env -i` や別の shell で）起動しない。session を明示した場合は、`HERDR_SESSION=<名前> gg-ship-wait-child ...` の形で渡す

## 復元のとき（Root モード）

1. `herdr pane report-metadata "$HERDR_PANE_ID" --source custom:ship --token role="Lead Session"`、続いて `gg-ship-pin-lead` で本人の表示を復元する
2. root-mode.md の割当記録を先に復元する。記録した target・Worktree・branch と `herdr tab list --workspace "$HERDR_WORKSPACE_ID"`、`git worktree list --porcelain` を照合する。Goal label だけで所有・完了を判断しない。記録のない旧 Session は自動で閉じず、状況を確認して人に報告する
3. 未 closed の各割当について、`id > after_event_id` かつ `data.ship.outcome` が `verified|blocked|failed` の result だけを確認する。古い result・途中報告の存在では片付けない
4. 有効な final result がある → root-mode.md の結果確認へ。停止確認・片付けが済んだら割当を closed にする
5. 有効な final result がない → 担当を `in_flight` として残し、同じ `after_event_id` で下の wait を張り直す。target が消えていれば gone と同じく報告し、重複起動しない

## 起動

- ユーザーが `/gg-ship` を打った、または ship を使うよう明示的に頼んだ場合に起動する。lead-handoff.md の自動再開は元の依頼の継続。そのほかの自動起動は先に人へ確認する
- root-mode.md の規則で外部 Worktree を helper により準備・再利用する。既存の未 merge branch に `-b` を付けて作り直さない。残存 WIP は brief に記す
- 起動前に result の `after_event_id` と `ship_assignment` を記録し、返った `assignment_event_id` を brief に入れる。まだ新しい Session が無いことも確認する
- `herdr tab create --workspace "$HERDR_WORKSPACE_ID" --cwd <Worktree の絶対パス> --label "GOAL-012: <title>" --no-focus`。tab と pane ID を控える
- `herdr agent start <未使用の agent 名> --kind claude --pane <pane ID> -- --model <sonnet|opus> --effort <medium|high>`。model と effort は SKILL.md の「model と effort」の表から選ぶ（`--` 以降は claude の引数としてそのまま渡る。実行されるのは `claude --model <m> --effort <e>`）。permission mode は指定しない。実際の pane ID を割当の target に記録し、その後の操作はその ID を使う。`agent_not_ready` なら画面を読み、人へ伝える。動いている agent を重ねて起動しない
- mini-goal-brief を埋めて `/tmp/ship-brief-<project_id>-GOAL-012.md` へ Write してから、`herdr agent prompt <pane ID> "<brief の絶対パス> を Read し、その指示に従う"` で渡す。本文を shell 引数に埋め込まない。timeout/stalled は未配信の証拠ではない。画面で届いたかを確認してから、未配信と確定した場合だけ送り直す
- 追加指示は別の `ship-brief-<project_id>-GOAL-012-msg-<連番>.md` に Write し、そのパスだけを同じ target に送る。送る前に `herdr agent get <pane ID>` を確認し、`blocked` なら送らず人へ伝える

## 待ち方

割当時の固定基準で `gg-ship-wait-child GOAL-012 <pane ID> --after-event-id <N>` を background の Bash で起動する。単独コマンドを `run_in_background: true` で呼び、担当ごとに別の Bash 呼出しにする。`( ... &)`・`nohup`・`> log 2>&1 &`・`;` は付けない（起動コマンドの終了通知と waiter の最終 JSON 通知を取り違えるため）。張り直し・復元でも N は同じ。開始時点の最新 result を取り直してはいけない（開始前に記録された今回の final result を見落とすため）。

張る前にも、割当の基準より新しい**有効な final result** だけを確認する。存在すれば結果確認へ進み、なければ wait を張る。result の有無だけで分岐しない。

- `event=result` → `result_event_id` と outcome を root-mode.md の条件で再確認する。担当がまだ `working` なら直ちに閉じず、final result 確定後の終了確認に限って `herdr agent wait <pane ID>` を使ってよい。`blocked` は代わりに答えず人へ伝える。idle/done と担当 turn・background 処理の完了が確認できてから片付ける
- `event=blocked` → 画面を読み、人へ伝え、`herdr notification show "GOAL-012 が入力を待っています" --body "<title>" --sound request` で通知する。承認や選択に代わりに答えない。turn を終える前に同じ N で wait を張り直す
- `event=stalled` → 画面を読む。subagent/shell 待ちなら黙って張り直す。質問なら blocked と同じく伝える。終了済みで最終 result の書き忘れなら記録を 1 回だけ促す。送信前の blocked 確認は必須。同じ画面なら `--stall-after` を 180 → 600 → 1200 → 2400（上限 3600）と延ばし、動き出したら既定へ戻す
- `event=gone` → tab と今回の final result を確認する。結果がなければ中断として人へ報告する。古い result で終了済み扱いにしない

final result が無い動作中の担当に、一般の `herdr agent wait` や自作 sleep/DB polling を使わない。短い idle を完了と誤認するため。turn を終える前に、結果未回収の各担当にまだ戻っていない wait があるかを確認する。初めから blocked の場合も先に人へ伝えてから同じ N で張る。

## 片付け

今回の final result の確認と、当該担当の turn・background 処理が完了し、承認・質問 UI 待ちでないことを確認した後だけ行う。`working`・`blocked`・`unknown` のまま閉じない。

`herdr tab close <記録した tab ID>` → merge 済み・clean な Worktree だけを `git-worktree` Skill の helper で削除 → この割当の brief/追加指示を消す → `ship_assignment_closed` を記録する。自分の tab は対象外。未 merge・未 commit の Worktree と branch は保持し、次回の新 Session で再利用する。削除は新規作成時と同じ `GIT_WT_DEFAULT_DIR`、返却された外部パスを使い、パスを推測しない。
