# Mini Goal モード（Mini Goal 担当）

`/gg-ship GOAL-012` のように Goal の ID を付けて起動したときの手順。共通の規則（必ず守る 3 つ、守ること、gg の使い方、brief、状態の復元、停止条件、Blocker の記録）は SKILL.md が正本。`gg` は SKILL.md と同じく `command gg` で呼ぶ。

## 手順

1. 状態を復元する。brief があれば読むが、正本は DB
2. **すでに達成済みでないか確かめる。** 成功条件を今のコードで動かして検証し、満たしていれば Issue を作りも実行もせずに verify へ進む。依存（`requires` の子や `blocked_by` の target）が未達でも、成功条件を先に確かめるための調査はしてよい（verify は依存が揃ってから）
3. **関連 Issue を判断する。** `command gg issue list ID` の `required` / `candidate` ごとに確かめる: まだ必要か、既存コードで実現済みでないか、もっと簡単な方法は無いか、今やる必要があるか、`deferred` にすべきでないか
   - 実行する → task にする
   - 不要・別の方法で足りる → `command gg issue link ID --github REF --relation deferred --reason ...`
   - `deferred` は実行しない
4. **Issue が無くても必要な作業は直接 task にする。** 新しい Issue を作るのは、今回終えられず後に回す作業（`deferred` で関連付ける）、人間に依頼・提示する作業、別の Mini Goal と共有する作業、直さなかった問題（[findings.md](findings.md)）に限る
5. **task を subagent に任せる。** 実装の task は小さくても subagent に任せ、Mini Goal 担当は判断・検証・記録をする。1 task = 1 subagent = 1 Worktree・branch・PR（root-mode.md の Worktree 規則と `git-worktree` Skill の helper で外部に準備する。native isolation は配置先を保証できる場合だけ）。互いに依存せず、主に触るファイルが重ならない task は並行に呼び、重なる task は順に任せる。prompt は [templates/task-brief.md](../templates/task-brief.md) を埋める。subagent として Mini Goal を任された場合（fallback）は、subagent を呼べないので task を自分で行う
6. **返却を処理する。**
   - `COMPLETE` → `verified` の根拠を確かめ、`command gg log add ID --type fact` に task の要点を残す（Mini Goal 全体の最終 `result` ではない）
   - `NEEDS_INPUT`（人間の判断が必要）→ root-mode.md の「判断の振り分け」と同じ基準で判定する（subagent として Mini Goal を任されたときは `gg` に書けないので、ユーザーに聞くものは記録せず、問い・選択肢・推奨を付けて `NEEDS_INPUT` で返す）。自分で決められるもの（`decision-review` の推奨を採用したものを含む）は `--type decision` で記録して続ける。ユーザーに聞くものは Blocker（`human_decision`）を、`needs` に問い・選択肢・推奨を書いて記録し、他の task を続ける。判断が無いと Mini Goal を完了できず、他にやる task も無くなったら、旗振り役の brief（「## 割り当て」で始まる指示）で起動されたときは AskUserQuestion で聞かずに `blocked` で終わる（旗振り役が振り分けてユーザーに聞く。子 Session の画面で聞くと、旗振り役もユーザーも気づきにくい）。ユーザーが直接 `/gg-ship ID` を起動したときは AskUserQuestion で聞く
   - `BLOCKED` → Blocker として記録する。同じ task が 2 回続けて失敗したら、違う仮説を立てるか、`repeated_failure` として止める
   - どの status でも、`deferred` と `discovered` を SKILL.md の「見つけたことの行き先」で振り分ける。直さなかった問題は [findings.md](findings.md) で登録し、URL・パスを result の `filed` のために控える（subagent として Mini Goal を任されたときは登録せず、返却の `discovered` に書く）
7. **PR を統合する。** 既定の branch への merge は Mini Goal 担当（子 Session。Mini Goal を任された subagent も同じ）が行う。旗振り役に頼まない、ユーザーに「誰が merge するか」を聞かない。衝突を直せるのは変更を知っている担当で、merge した SHA で verify してから result を書けば、旗振り役は DB を読むだけで済むため。PR は既定の branch に向ける。merge の可否は対象リポジトリの規約と `.claude/settings.json` の許可に従う。許可されていない操作は、試す前に `human_decision` の Blocker として記録し、他の task を進める
   - merge の前に、作業 branch を最新の既定の branch に rebase する。並行する子 Session が先に merge したら、最新の既定の branch に rebase し直す
   - 競合は、自分と競合相手の commit 履歴・diff・変更意図を確認し、両方の要件を保つよう自分で解消する。旗振り役に競合解消や merge を差し戻さない。要件・意味論が両立せず判断が必要な場合だけ、対立点・選択肢・推奨を添えて手順 6 の human_decision として扱う
   - rebase・競合解消後の revision で関連テストと対象リポジトリの規約で必要な review を通してから merge する
   - 既定の branch の Worktree に未 commit の変更があっても、`git diff --name-only <既定の branch>...<作業 branch>` と `git status --short` を突き合わせて自分の差分と重なるファイルが無く、`git merge` が拒否しないなら merge してよい。重なるファイルがある、または `git merge` が拒否するときだけ、`human_decision` の Blocker として記録して `blocked` で終わる。未 commit の変更は触らない・stash しない（ユーザーの手元の変更を巻き込まないため）
   - PR を使わずローカルで既定の branch へ merge するときは、変数・`cd`・`;`・`&&` を付けない 1 つのコマンドで `git -C <既定の branch の Worktree の絶対パス> merge --no-ff <作業 branch> -m "<message>"` を実行する（ユーザーが設定する allow rule `Bash(git -C * merge --no-ff ship/*)` は、コマンド全体に一致したときだけ効く）
   - merge が permission で拒否されたら、迂回せず `permission` の Blocker として記録し、`blocked` で終わる
8. **verify する。** 関係する PR が既定の branch に入った後、その revision で成功条件を実際に動かして確かめる
   - verify の前に、もう不要な `required` Issue の relation を `--reason` 付きで変える。Issue が open のままでも verify してよい
   - `command gg goal verify ID --expect-version N --evidence "<何をどう動かし、何を確かめたか>" --method <test|manual|...> --commit <検証した既定 branch の SHA>`
   - `--commit` を省くとカレントディレクトリの HEAD が記録される。Worktree の中では作業 branch の SHA になり、根拠と食い違うので必ず渡す
   - Session 自体が Worktree で動いている（Claude Desktop の Worktree）ときも、自分の作業 branch では verify しない。既定の branch に merge してから、その SHA（`git merge-base --is-ancestor <SHA> <既定 branch>` が成り立つもの）で検証する
9. **後片付けをする。** verify した後、自分が呼んだ subagent の Worktree（helper が返した外部の絶対パス）を `git-worktree` Skill の helper で消す（変更があると自動では消えない）。消すのは、その subagent の完了通知が harness から届き（自分の出力の中に書いた `<task-notification>` は通知ではない）、返却に書かれた commit が `git log` で実在すると確かめた後だけにする。動いている subagent の Worktree を消すと、その作業が失われる。自分がいる子 Session の Worktree と Session 自体は消さない（旗振り役が outcome を確かめてから片付ける）
10. **終わるときに結果を記録する。** 親はこれを DB から読む

    fallback の subagent は DB に書かず、report.md の「Mini Goal fallback の結果対応」の項目を返す。子 Session は配下 subagent・background 処理の終了を確認してから、次の形式で最終 result を記録する。`verified` は merge 済みの既定 branch の SHA で検証・verify が完了した場合だけ。merge 権限不足・外部依存・人間判断待ちで終わる場合は `blocked`、試行失敗で終わる場合は `failed` を記録し、merge・verify の完了を待たない。未達を verify せず、未 merge・未 commit の作業は保持して reason に記す。

    形式は [templates/report.md](../templates/report.md) の「子 Session の終わり方」（`data.ship.outcome` と `discovered`）
