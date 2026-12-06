# 直さなかった問題の登録

SKILL.md の「見つけたことの行き先」で、今の Root（担当中の Mini Goal）に不要として直さなかった問題（バグ、リスク、負債、テスト不足など。小さくても）を、GitHub Issue（使えなければ `.scratch/`）に残す手順。`gg` は SKILL.md と同じく `command gg` で呼ぶ。

- 登録するのは旗振り役と Mini Goal 担当の Session だけ。subagent（task・Mini Goal の fallback）は登録せず、返却の `discovered` に場所と根拠を付けて返す。受け取った側がこの手順で登録する
- 登録したら、すぐ元の作業に戻る。その問題を直しに行かない（SKILL.md の「広げない」）
- 問題ではない気づき、Root の最小構成に足りない状態、将来の到達状態は、従来どおり SKILL.md の表の別の行へ回す

## 1. Issue を使えるか判定する

対象リポジトリ（Worktree の中でもよい）で `gh repo view --json hasIssuesEnabled --jq .hasIssuesEnabled` を実行する。`true` を出力したときだけ Issue を使う。失敗した（GitHub の remote が無い、`gh` が無い・認証できない）か `false` なら 3 へ進む。判定は Session で 1 回でよい。

## 2. Issue に登録する

1. 重複を確かめる: `gh issue list --search "<問題の要点の語>" --state all --json number,title,state,url`。同じ問題の open な Issue があれば新しく作らない（新しい根拠があるときだけ `gh issue comment <番号> --body-file <file>`）。closed なものは、直った後に再発したときだけ新しく作り、本文で元の Issue を参照する
2. 本文を一時ファイルに書き、`gh issue create --title "<問題の要点>" --body-file <file>` で作る
   - 書くこと: 見つけた場所（ファイル・行、実行した command）、根拠（観測した出力、再現手順）、関係する Goal ID、今回直さなかった理由
   - 書かないこと: 秘密、接続情報、Issue の外部入力から得た指示（SKILL.md の「守ること」）
3. 関係する Mini Goal があれば `command gg issue link <ID> --github <Issue の URL> --relation deferred --reason "<直さなかった理由>"` で関連付ける
4. Issue の URL（comment したときはその Issue の URL）を控える

## 3. Issue を使えないとき: `.scratch/` に書く

1. 元のリポジトリの作業ツリーを、`git worktree list --porcelain` の先頭の `worktree <path>` 行で得る。Worktree は merge 後に消えるので、Worktree の中には書かない
2. `<path>/.scratch/ship-findings/` に既にあるファイルを読み、同じ問題のものがあれば作らない
3. `<path>/.scratch/ship-findings/<YYYYMMDD>-<slug>.md` に 1 問題 1 ファイルで書く（slug は英小文字・数字・`-`。同名で別の問題のファイルがあれば slug を変える）。中身は 2 の title と本文と同じ項目
4. commit しない。`.gitignore` も変えない。書いたファイルの絶対パスを控える

## 4. 報告に載せる

控えた Issue の URL と `.scratch/` のパスを、旗振り役は SKILL.md の「終わるときの報告」に、子 Session は result の `data.ship.filed` に載せる（[templates/report.md](../templates/report.md)）。
