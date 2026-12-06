# 子 Session（Claude Desktop）

Claude Desktop の Code タブで `mcp__ccd_session__start_session` が使えるときに、旗振り役が子 Session を起動・片付けする手順。いつ子 Session にするか、同時に最大 10、brief、結果を DB で受け取ること、使い捨てにすることは SKILL.md と root-mode.md が正本。

## 起動

まず root-mode.md の割当基準と Worktree 規則に従う。native API が規約の外部配置と残存 Worktree の再利用を保証できない場合はこの経路を使わず、helper で準備した外部 Worktree の subagent 経路へ戻る。未確認の API 引数を推測して渡さない。

起動前に `after_event_id` と `ship_assignment` を記録し、`assignment_event_id` を brief に入れてから、`mcp__ccd_session__start_session` を次の引数で呼ぶ。

- `initiation`: ユーザーが自分で `/gg-ship` を打った、または ship Skill を使うよう明示的に頼んだ turn では `"user_asked"`（Mini Goal を別 Session で並行に進める Skill と知って頼むことを依頼とみなす）。ユーザーが ship に触れず、発言が description に一致して自動で起動した場合は `"own_initiative"` にし、カードの開始をユーザーに委ねる
- `title`: `GOAL-012: <title>`（60 文字未満）
- `prompt`: mini-goal-brief を埋めたもの。prompt 先頭の `/gg-ship` は slash command として起動しないので、brief の冒頭で「Skill ツールで `gg-ship` を引数 `GOAL-012` で起動し、その手順に従う」と指示する
- `context: "fresh"`、`background`: Root の title と成功条件の要約（80 文字以上）
- `use_worktree: true`、`branch_name`: `ship/goal-012`

起動応答の Session ID・実際の Worktree を割当記録に残す。有効な final result は割当時の `after_event_id` より新しく、`ship.outcome` が既知の値であるものだけ。古い結果で復元・archive しない。

起動後の追加の指示は、新しい Session を作らず `SendMessage` で送る。

## 報告で起こされた turn

子 Session がターンを終えると、報告の冒頭が `<side-sessions-event>` として届く。この turn では app が開始を拒否する（提案しかできない）。

- 必要な子 Session はユーザーの turn のうちにまとめて起動する
- event の turn で次の Mini Goal が出てきたら、root-mode.md の担当の表で subagent になるものは subagent に任せ、子 Session になるものは `own_initiative` のカードにして「カードを開始するか、続けてと送ってほしい」とユーザーに伝える

## 片付け

root-mode.md の「使い捨てにする」に従い、今回の final outcome を DB で確かめ、担当 turn・background 処理の完了と、承認・質問 UI 待ちでないことを確認した後に閉じる。子 Session の archive・close を行うツールが使えればそれで行い、無ければ archive してほしいことをユーザーに伝える。

Session の終了と安全な片付けを確認できてから `ship_assignment_closed` を記録する。archive 手段がなく人へ依頼した段階では closed にせず、新規割当から除外する。
