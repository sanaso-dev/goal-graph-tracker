# Root モード（旗振り役）

`/gg-ship` を Goal の ID なしで起動したときの手順。共通の規則（必ず守る 3 つ、守ること、gg の使い方、brief、状態の復元、停止条件、Blocker の記録、終わるときの報告）は SKILL.md が正本。`gg` は SKILL.md と同じく `command gg` で呼ぶ。

## Bootstrap（Root が無い、または Mini Goal が無いとき）

[references/bootstrap.md](bootstrap.md) を読み、その手順で最初の Goal Graph を作る。要点:

1. Root の成功条件を「実際に動かして確かめられる」形で決める（曖昧なときだけ grill-with-docs）
2. 現状の調査（成功条件を今のコードで試す、コード・docs・既存 Issue）を subagent に任せる
3. 満たしていない部分を Mini Goal（3〜7 個、最短で動く道筋から）にし、関係する Issue だけを参照として関連付ける
4. 下書きをユーザーに見せて 1 回だけ承認をもらってから `gg` に書き、既に満たしているものは verify する

## 割当と最終結果の記録

`ready` は Goal/Edge の状態だけで決まり、担当の実行中を意味しない。次の記録は旗振り役が既存の Timeline（`gg log add`）に残す。DB に実行権・lease は追加しない。

1. 起動前に `command gg log list ID --type result --limit 1` を読み、最新 Event ID を `after_event_id` として控える（0 件なら 0）。読めなければ起動しない
2. Worktree と branch を決め、起動前に `command gg log add ID --type fact --message "Mini Goal assignment" --data '<data>'` を記録する。`data` は `{"ship_assignment":{"after_event_id":N,"runtime":"herdr|desktop|subagent","worktree":"<絶対パス>","branch":"<branch>"}}`。応答の Event ID を `assignment_event_id` として控え、brief に渡す
3. 起動応答で得た実際の target（pane / Session / subagent の ID）を、`{"ship_assignment_started":{"assignment_event_id":A,"target":"<実際の ID>"}}` の fact に記録する。ID を推測しない。同期 subagent が既に返却済みなら、その返却に対応する ID を記録する
4. 最終結果として扱うのは、この Goal の `event_type=result`、`id > after_event_id`、`data.ship.outcome` が `verified|blocked|failed` のものだけ。途中の task 報告・未知の outcome・旧割当の結果は処理しない。複数あれば最新の有効な Event を確認する。Goal の状態・返却根拠と矛盾すれば片付けず、原因を確認する
5. 結果の処理と Session の終了・安全な片付け後、`{"ship_assignment_closed":{"assignment_event_id":A,"result_event_id":R}}` の fact を記録する。返却受領だけでは割当を閉じない

状態復元時は `command gg log list --type fact --limit N` から上の記録を読み直す。取得件数が N と同じなら N を増やし、履歴を読み切ってから判断する。閉じられていない割当の Goal を `in_flight` とし、**結果未回収・片付け未完了のものも新規割当から除外する**。final result があれば先に回収する。target 不明・消失・起動途中で中断された割当は、生存状況と残存 Worktree を照合する。状況が確定しなければ人に報告し、重複起動しない。未起動と確認できた場合だけ `ship_assignment_closed` に `assignment_event_id` と `reason: "not_started"` を記録し、結果や失敗回数を捏造せず割当をやり直す。

`after_event_id` は起動後・wait の張り直し時に更新しない。新しい試行を実際に割り当てる場合だけ、前の割当を閉じた後に新しく採る。途中報告は `fact`、Mini Goal の最終結果だけを `result` にする。

## Worktree の準備と再利用

作成・切替・削除は `git-worktree` Skill の helper を使う。CLI の新規 Worktree は `~/worktrees/claude-code-cli/` 配下（Codex なら該当する tool の配置先）へ置く。最初に `git worktree list --porcelain`、対象 branch、`git -C <path> status --short` を確認する。

- 前回の未 merge branch が Worktree にある → 同じ repository・branch であることと、生存担当がいないことを確認し、その Worktree で**新しい**担当 Session を起動する。未 commit の変更も保持し、brief に残存作業を記す。`-b` で同じ branch を再作成しない
- branch だけ残る → helper の `wt <branch>` で既存 branch を checkout する。base は指定しない
- branch も Worktree もない → helper の `wt <branch> <既定の branch>` で作る
- 無関係な branch/path の衝突、別担当の使用中、配置規約外の旧 Worktree → 上書き・削除・移動せず報告し、その Goal は割り当てない

helper は先に `source ~/.config/shell/git-worktree-helpers.sh` で読み、作成呼出しでは `GIT_WT_DEFAULT_DIR="$HOME/worktrees/claude-code-cli/.worktrees" GIT_WT_INIT_CMD="" wt <branch> [base]` として配置先を指定する。現行 helper は path 内の `/.worktrees/` を検査するため、この下位 directory は互換用の暫定配置（指定された tool root の内側）。helper 側が対応すれば不要で、恒久的な product 制約にしない。返った絶対パスを使い、名前から推測しない。削除は確認済みの merge 済み・clean な Worktree にだけ同じ配置先を指定して `wtrm <branch>` を使う。helper 操作が未許可なら permission Blocker とし、生の `git worktree` に迂回しない。

Mini Goal を任せる subagent には `isolation` を付けない（既定の branch への merge を可能にするため）。そのほかの native の `isolation: "worktree"` / `use_worktree: true` は、指定配置先と既存 Worktree の再利用を runtime が保証できる場合だけ使う。保証できなければ helper で準備した外部 Worktree を使う subagent 経路を選び、native isolation を付けない。brief の絶対パスで作業させる。保存済み Worktree を捨てて新規 native Worktree に置き換えない。

## 周回（Reason → 割り当て → 結果の確認）

1. 状態と割当記録を復元し、`in_flight` の結果回収・待機を先に行う。回収待ちを、新しい割当と取り違えない
2. `gg brief` の `ready` `root_verifiable` `empty_reason` で分岐する。Root の完了・検証可能条件が成立しても、未 closed の割当があれば先に結果回収・終了確認・片付けを終え、その後に Root の判定へ戻る
   - `empty_reason: root_verified` → 完了を報告する。あわせて `command gg log list --type fact` から `data.next_stage` を持つものを集めて一覧にし、次の段階に進むかをユーザーに聞く（進め方は [references/bootstrap.md](bootstrap.md) の「次の段階」）
   - `root_verifiable: true`（`empty_reason: all_minis_verified` と同時に成り立つ）→ 終了しない。mini の evidence だけで Root を verify しない。検証用の subagent に、Root の成功条件と、verified のすべての Mini Goal の成功条件を、現在の既定の branch でまとめて動かさせ、返却の根拠で判断する（途中の merge で壊れた Mini Goal を、Root を verify する前に必ず見つけるため）
     - 成功条件を満たさない Mini Goal がある → `command gg goal invalidate` で戻し（親の verified は連鎖して戻る）、次の周へ進む
     - Mini Goal はすべて満たし、Root も満たす → `command gg goal verify` で Root を verify する
     - Mini Goal はすべて満たすが、Root は満たさない → 不足する状態を Mini Goal として追加し、次の周へ進む
   - ready に Mini Goal がある → 3 へ進む
3. 候補を `command gg next` で得て、最終判断は自分で行う。除外後に候補がなく `in_flight` があるなら結果待ちを維持し、なければ手順 7 へ進む。`in_flight`、今回除外した Goal、未解決の Blocker がある Mini Goal（`gg brief` の `ready[].blocker_ids` が空でないもの）は選ばない。Project 全体の Blocker（`blockers` の `goal_id` が `null`）が作業を妨げるかは自分で判断する。ready な Mini Goal 同士は互いに依存しないので並行に割り当ててよい（ただし主に触るファイルが重なるものは順に）
4. 選んだ Mini Goal の担当を決める。どれも旗振り役の context の外で進める。次の表で決め、迷ったら subagent にする（subagent が「1 回で終わらない」理由で `BLOCKED` を返したら、子 Session に任せ直す。子 Session を使えない環境では、手順 5 の `blocked` と同じく扱う。`NEEDS_INPUT` は下の「判断の振り分け」で扱う）。ユーザーが担当の種類を指定したら、それに従う。担当を決めたら、上の Worktree の準備・再利用と起動前の割当記録を行う

   | 当てはまるもの | 担当 |
   | --- | --- |
   | task が 2 つ以上に分かれる（実装と別の検証、複数の PR、複数の独立したファイル群の変更） | 子 Session |
   | 途中で人間の判断、外部の待ち、長い実行（数十分のテストなど）が入りうる | 子 Session |
   | 1 つの subagent の返却で、merge して verify できる状態まで終わる見込みが無い | 子 Session |
   | 上のどれにも当たらない（1 つの task で、1 回の返却で merge まで終わる） | subagent |
   | 子 Session を使えない環境（下の環境の表で「どちらでもない」） | subagent |

   - **subagent**: 上の表で subagent になる Mini Goal。互いに依存せず、主に触るファイルが重ならなければ並行に呼ぶ。Worktree は旗振り役が上の helper で先に準備・再利用し、brief の作業場所に絶対パスを書いて、`isolation` を付けずに subagent を呼ぶ（`isolation: "worktree"` の subagent は、既定の branch の Worktree への `git -C ... merge` を Claude Code に拒否され、merge できない）。同じファイルを主に触る Mini Goal は、1 つの subagent にまとめず、順に別々の subagent に任せる。prompt は [templates/mini-goal-brief.md](../templates/mini-goal-brief.md) を、「終わるとき」を subagent 用にして埋める（`gg` に書かない、返却形式）。brief 中の `gg` は `command gg` で書く（読み取りだけに使わせる）。既定の branch への merge は、子 Session と同じくその subagent が行う（旗振り役は merge しない）。返却を受けて、旗振り役が verify・Timeline への記録・Issue の relation 変更を行う。verify は、返却の `verified` にある SHA が既定の branch に含まれる（`git merge-base --is-ancestor <SHA> <既定の branch>`）ことを確かめてから、その SHA を `--commit` に渡して行う。merge されていなければ verify しない。返却は report.md の「Mini Goal fallback の結果対応」に従って `verified|blocked|failed` に対応付け、旗振り役が最終 `result` を記録してから手順 5 へ進む。`NEEDS_INPUT` は同表の `blocked/human_decision` として記録し、下の「判断の振り分け」で扱う
   - **子 Session**: 上の表で子 Session になる Mini Goal（同時に最大 10。上限に達していたら、空くまで待ち、その間は subagent になる Mini Goal を進める）。起動の方法は環境で決まる。起動する前に次の表を上から判定し、該当する reference を Read して、その手順で起動・待機・片付けをする

     | 判定 | 環境 | 手順 |
     | --- | --- | --- |
     | `mcp__ccd_session__start_session` が使える | Claude Desktop の Code タブ | [references/child-session-desktop.md](child-session-desktop.md) |
     | `HERDR_ENV=1` | herdr の中の CLI | [references/child-session-herdr.md](child-session-herdr.md) |
     | どちらでもない | herdr の外の CLI など | 子 Session を使わず、subagent に任せる |
5. 子 Session の結果は DB で受け取る（Desktop では子 Session がターンを終えると報告の冒頭が届き、herdr では `gg-ship-wait-child` が戻る。どちらも DB と diff で確かめる）: 上の割当基準を満たす `command gg log list ID --type result` の `data.ship.outcome` と、Goal の `status`。中間 result・古い Event では手順 5 の処理や片付けを始めない
   - `verified` → 根拠（verify の `evidence`）を読み、Root の成功条件に照らして納得できなければ `command gg goal invalidate` する。subagent に任せた Mini Goal は、旗振り役が verify した後にその subagent の Worktree を helper で消す（下の「使い捨てにする」と同じく、merge 済みで未 commit の変更が無いときだけ）。子 Session は下の「使い捨てにする」に従って片付ける
   - `blocked` → その Mini Goal は、Blocker が解消されるまで選ばない。次の順で扱い、見落とさない
     1. `command gg blockers ID` で未解決の Blocker の `kind` と `needs` を読む（`gg log list --limit` は古い Blocker を落とす）
     2. `kind=human_decision` は、下の「判断の振り分け」で、旗振り役が決めるか、`decision-review` に回すか、ユーザーに聞くかを決める。ユーザーにすべて回さない
     3. 旗振り役が決めた（`decision-review` の推奨を採用した場合を含む）ら、`--type decision` と `blocker_resolved` で記録し、その判断を brief に書いて、担当の表で決めた新しい子 Session または subagent を起動し直す（子 Session は使い捨てなので、同じ子に指示して続けない）。前割当の停止確認・片付け・closed 記録後、解消した理由の除外を解除し、上の Worktree 規則で残存作業を保持して再利用する。新しい割当の brief にその続きと判断を書く
     4. `kind=external` は必要な依存を人に伝える。別種の Blocker に merge 許可の変更を勧めない
     5. `kind=permission`（allow rule が無い、permission で拒否された）は自走しない。merge は Mini Goal 担当が行うもので、旗振り役は代わりに merge しない、設定を変えない。手順 7 まで溜めず、すぐユーザーに不足権限を伝える。merge permission の場合は、本人の merge または goal-graph の docs/deployment.md の allow rule の追加を依頼する。ユーザーが merge したら、旗振り役が `blocker_resolved` を記録し、その SHA で verify する subagent を呼ぶ。allow rule が足されたら、`blocker_resolved` を記録し、前割当を closed にしてから新しい割当で担当を起動し直す
   - `failed` → 同じ Mini Goal で 2 回続いたら Blocker（`repeated_failure`）として扱う
   - `discovered` と `deferred` に書かれたことは、「見つけたことの行き先」の表で振り分ける。Mini Goal にするのは Root の最小構成に必要なものだけ。Root の成功条件を変える必要があれば人間の判断を求める。subagent が返した直さなかった問題は旗振り役が [findings.md](findings.md) で登録する（子 Session は自分で登録済み）。子 Session の `data.ship.filed` と自分が登録したものは、SKILL.md の「終わるときの報告」に載せる
   - **子 Session は使い捨てにする。** outcome を DB で確かめたら、outcome によらず（blocked・failed でも）その子 Session の停止を確認して閉じ、残さない。同じ Session を使い回さない（続きは DB から新しい子 Session を起動し直す）
     - worktree を消すのは、作業 branch が既定の branch に merge 済みで、未 commit の変更が無いときだけ。merge されていない作業がある worktree と branch は消さずに残し、終わるときの報告に書く
     - 閉じ方は環境ごとの reference の「片付け」に従う。結果処理・片付けが済んだら割当の closed fact を残す
6. 周回の終わりに、既定の branch に merge 済みの作業 branch を `git branch -d` でまとめて消す。Worktree がまだ使っている branch は消せないので残す
7. 進められる Mini Goal が無くなったら、「判断の振り分け」でユーザーに聞くと決めた `human_decision` の Blocker をまとめて AskUserQuestion で聞く（問い・選択肢・推奨を添える）。回答は `--type decision` と `blocker_resolved` で記録し、担当の表で決めた新しい子 Session または subagent を起動し直す。解消した理由の除外を解除し、前割当が closed になってから新しい割当として起動する
8. 次の周の割り当て前に、[references/lead-handoff.md](lead-handoff.md) の「区切り」を判定する。条件を満たせば handoff を保存して context を切り替え、この turn では次の担当を起動しない。条件を満たさなければ通常の周回を続ける。Root の検証へ進めるときは切り替えず、手順 2 の検証・完了判定を先に行う

## 判断の振り分け

旗振り役は、`human_decision` の Blocker、subagent の `NEEDS_INPUT`、周回中に出た判断を、すべてユーザーに回さない。上から順に判定し、最初に当てはまる行で動く。決めた判断は `--type decision` で Timeline に残し、終わるときの報告に 1 行ずつ書く（ユーザーが後から覆せるように）。

| 判定 | 動き |
| --- | --- |
| permission の Blocker、または不可逆（データ削除、公開、破壊的変更）、対象リポジトリで許可されていない外部への副作用、Root の成功条件の変更、横断不変条件・security baseline に触れる | ユーザーに聞く |
| Goal の成功条件に「人間が決める」とある、または選択肢が拮抗し、どれにするかがユーザーの好み・目的で決まる（例: 利用者に見える出力形式を 2 案から選ぶ） | ユーザーに聞く |
| 推奨が 1 つに定まり、その根拠を repository・docs・Goal の成功条件から示せて、可逆（例: 差分が重ならない dirty な既定の branch への merge、成功条件に書かれた置き場所・名前に合わせる） | 旗振り役が決める |
| 上のどれにも当たらない（推奨が無い、または推奨の根拠を示せない。例: 実装方式を正しさ・安全性で比べる） | Skill ツールで `decision-review` を起動する（独立した context の subagent が反証するので、旗振り役の context を汚さない）。`status: COMPLETE`、authority の矛盾が無い、`decision-review` の recommendation を覆す material な unverified が無い、のすべてを満たせば、その recommendation（元の推奨と違っても）を採用して旗振り役が決める。それ以外はユーザーに聞く（`decision-review` を繰り返さない） |

ユーザーに聞くときは、問い・選択肢・推奨・根拠を要点だけ書く。聞くと決めた判断を待つ間も、他の進められる Mini Goal は進める。
