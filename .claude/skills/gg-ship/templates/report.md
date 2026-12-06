# 報告の形式（subagent の返却と、子 Session の終わり方）

返却と記録の形式の正本。brief（[task-brief.md](task-brief.md)、[mini-goal-brief.md](mini-goal-brief.md)）には、該当する節の中身をそのまま貼る（subagent はこのファイルを読めないため、参照だけでは足りない）。

## subagent の返却

task を任せた subagent と、Mini Goal を任せた fallback の subagent で共通。`deferred` と `discovered` は、該当が無ければ「なし」と書く。

```text
## 返却（この形式で返す）
status: COMPLETE | BLOCKED | NEEDS_INPUT
scope: 実際に扱った範囲（使った skill、該当する skill が無かった場合はその理由）
result: 何をしたか（branch / PR を含む）
verified:
  - 成功条件を実際に動かして確かめたことと、その根拠（command と結果）
unverified:
  - 確かめていないことと、その理由
deferred:
  - 範囲外として見送ったこと
discovered:
  - Root の成功条件を満たすのに不足していると分かった状態
  - 直さなかった問題（バグ、リスク、負債、テスト不足など。小さくても書く）と、見つけた場所（ファイル・行、command）と根拠。Issue は作らない（受け取った側が登録する）
next_action: 呼んだ側が次にすべきこと。NEEDS_INPUT なら人間に決めてもらう問いと選択肢
```

呼んだ側は、`status` と必須の項目が揃っているかを確かめる。形式が違えば、brief が正しく渡らなかった印として扱い、根拠を確かめ直す。`deferred` と `discovered` は、SKILL.md の「見つけたことの行き先」で振り分ける（直さなかった問題は、受け取った側が [references/findings.md](../references/findings.md) で登録する）。

## Mini Goal fallback の結果対応

task の共通返却には追加しない。Mini Goal を任された subagent は共通返却に `ship_outcome`、`blocker_kind`、`reason` を追加する。DB には書かず、旗振り役が次表で最終 result・必要な Blocker を記録する。

| status | ship_outcome | blocker_kind | 条件・親の処理 |
| --- | --- | --- | --- |
| COMPLETE | verified | null | merge 済み SHA と成功条件の証拠あり。親が SHA 到達・証拠を確認し、その SHA で verify した後に result を記録 |
| NEEDS_INPUT | blocked | human_decision | 未決の問い・選択肢を reason に記す。親が Blocker を記録し、root-mode.md の「判断の振り分け」で処理する |
| BLOCKED | blocked | permission または external | 不足権限・外部依存と解消条件を reason に記す。親が対応する Blocker を記録 |
| BLOCKED | failed | null | 検証・実装の試行が失敗し、この担当では達成できない。試した仮説・失敗の証拠を reason に記す。親は failed result として連続失敗を数える |

欠落・表にない組合せ・Goal 状態との矛盾は推測で補わず返却元に確認し、verify・片付け・新規割当をしない。`blocked` を `failed` と数えず、同じ result Event を二度数えない。2 回連続の失敗は SKILL.md の停止条件へ進む。task の `COMPLETE` は進捗 fact で、Mini Goal の verified を意味しない。

## 子 Session の終わり方

子 Session は返却の代わりに、Goal Graph に最終結果を記録して終わる。旗振り役はそれを DB から読む。`filed` には、この担当で登録した Issue の URL と `.scratch/` のファイルパス（references/findings.md）を書く（無ければ空の配列）。subagent の `discovered` の登録も、result を記録する前に済ませる（後から登録したものは旗振り役に届かない）。`verified` は merge・成功条件の検証・verify 完了後だけ。`blocked` / `failed` はそれらを完了できなくても記録し、理由・不足条件・残存 Worktree を message に残す。どの outcome でも、配下 subagent・background 処理を終了確認してから最終結果とし、未完の作業を成功扱いにしない。

```text
`gg log add {GOAL_ID} --type result --message "<要約>" --data '{"ship": {"outcome": "verified|blocked|failed", "discovered": ["<Root の成功条件に不足していると分かった状態>"], "filed": ["<登録した Issue の URL または .scratch/ のファイルパス>"]}}'` で記録する。
```
