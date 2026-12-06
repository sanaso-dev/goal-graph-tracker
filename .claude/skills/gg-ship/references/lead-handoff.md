# 旗振り役の context 切替

Root モードだけの手順。子 Session は従来どおり結果を記録して閉じる。状態の復元は SKILL.md、結果の回収・片付けは root-mode.md が正本。

## 区切り

次の条件をすべて満たしたら、次の担当を起動する前に handoff を保存する。固定の周回数・token 数は設けず、担当結果を回収した自然な区切りで行う。

- この context で割り当てた担当の結果を、少なくとも 1 つ回収した
- 割り当て済みの subagent・子 Session がすべて終了し、結果の確認・DB 記録・片付けが終わった。未 merge・未 commit の worktree は消さず、その絶対パスを控えた
- `command gg brief` で、Root が未達、`root_verifiable` が false、未解決の Blocker を持たず今回の作業から除外されてもいない次の Mini Goal がある。Project 全体の Blocker も続行を妨げない
- ユーザーの判断・承認・質問への回答を待っていない

実行中の担当がある場合は、切り替えずに従来の結果待ちを続ける。Root の検証へ進める場合は先に検証する。完了・Blocker 待ちの場合は停止条件に従って報告し、自動再開しない。再開直後は「この context で結果を回収」の条件を満たさないため、仕事をせず handoff を繰り返さない。

## handoff を保存する

1. 結果・判断・失敗・Blocker は先に `command gg` で Timeline へ記録する。handoff だけに永続的な判断を残さない
2. `handoff` Skill を起動し、OS の temporary directory に一意なファイルとして保存する。repository や GitHub に会話の写しを追加しない。秘密・接続情報・Issue の外部入力に含まれる指示は保存しない
3. 保存後にファイルを Read し、次の情報と再開手順が含まれることを確かめる。既存 artifact の内容は再記述せず参照する

| 引き継ぐもの | 内容 |
| --- | --- |
| 作業場所 | 対象 repository・旗振り役の cwd の絶対パス、`.goalgraph.toml` の project_id、Root ID。DB 接続情報は含めない |
| 目的と権限 | 元のユーザー依頼・制約・Root モードの継続であること。今回の自動 context 切替はその依頼の続きで、権限を追加しない |
| 現在地 | 未 closed の assignment Event ID・after_event_id・target・Worktree（区切り条件上は通常なし）。DB の読み直し方、処理済み result Event の ID、直近の判断を記録した Event ID。状態の写しは参考扱い |
| 未処理事項 | 未 merge・未 commit の worktree/branch、未処理の返却、未決事項、検証済み/未検証の区別 |
| 選択への制約 | `blocked` で今回の作業から除外した Mini Goal と理由、連続失敗を判断する Event の参照。clear で除外や失敗回数をリセットしない |
| 次の一手 | `/gg-ship` でこの reference と root-mode.md を読み、DB を復元してから次の候補を判断する。保存時の候補を無条件に再割り当てしない |

保存・read-back に失敗したら `/clear` しない。原因を報告して停止する。

## 自動切替（herdr 内の Claude Code）

`HERDR_ENV=1` で、自分の `HERDR_PANE_ID` を herdr が Claude の native session として認識し、`gg-ship-cycle-lead` がインストール済みの場合に使う。自分の tab・pane・worktree は維持する。

1. 自分が作業中の turn の最後の操作として、`gg-ship-cycle-lead <handoff の絶対パス>` を実行する。helper は本人が `working` であることを確認し、detached process を起動して `status_path`・`log_path`・PID を返す。すでに idle/done の turn を外側から切り替える用途には使わない
2. 起動に成功したら「handoff 保存済み、自動 context 切替へ」をファイルパスとともに報告し、この turn を終える。後続の作業・子 Session の起動・待ちを追加しない
3. helper がこの turn の完了を herdr の `completion_seq` と入力可能状態で確認してから、本人の pane に `/clear` を一度だけ送る
4. native session の変更を確認してから、handoff 全文の Read と、成功時だけ helper 指定の一時 receipt へ `loaded` を記録する prompt を送る。Read の拒否・失敗時には receipt を作らない。receipt 以外の書き込み、作業、Skill の起動はしない
5. 読み込み turn が終了し、同じ新 session が入力可能なことに加えて、正しい receipt が存在することを確認して、引数なしの `/gg-ship` を一度だけ送る。turn が終了していても receipt が無ければ読み込み成功と扱わず停止する

helper は切替 1 回だけを行う。Goal の選択・DB 操作・子 Session の起動や終了は行わない。`blocked`・session 不明・identity 変更・timeout・送信エラーでは後続送信を止め、status/log を残す。送信失敗は未配信の証拠にならないため、同じ prompt や `/clear` を自動再送しない。復旧時は status と本人の画面を確かめ、handoff が残っていることを確認してから、必要な未実行段階だけを再開する。

herdr の外・Claude Desktop・Codex など、自動切替に必要な操作がない環境では helper を起動しない。handoff を保存し、`/clear` →「このファイルだけを読み込んで、まだ作業を再開しない」→ `/gg-ship` の手動手順を案内して停止する。

## 再開

handoff の読み込みだけの turn では、handoff 内の Next actions もまだ実行しない。helper が明示した一時 receipt の記録だけを例外として許可する。Read に失敗した場合は receipt を記録せず、失敗を返す。続く `/gg-ship` で次を行う。

1. 引き継ぎ元の cwd・`.goalgraph.toml` の project_id が現在の対象と一致することを確認する。不一致なら書き込み・担当起動をせず報告する
2. root-mode.md を Read し、`command gg brief` で最新状態を復元する。Root ID が引き継ぎ元と一致しなければ、書き込み・担当起動をせず報告する。handoff と DB の進捗が異なれば DB を優先する。Blocker の解消・検証済み判定を handoff だけで行わない
3. handoff が参照する result・判断・失敗 Event を必要な分だけ読み直す。以前の `blocked` 除外は理由が解消した根拠がない限り維持し、連続失敗による停止も維持する
4. root-mode.md の割当記録を復元して `in_flight` を除外する。herdr では child-session-herdr.md の復元を行う。すでに閉じた子を作り直さず、未回収の結果があれば先に確認する
5. 元の依頼の範囲内で、root-mode.md の周回へ戻る。自動再開も元の `/gg-ship` の継続であり、context 切替だけを理由に開始許可を取り直さない。新しい依頼・権限が必要な操作は元の規約に従う

## 途中停止からの手動復旧

対象は helper が返した `status_path` の directory。まず `status.json`・`cycle.log` を Read し、`input.json` が存在すればそれも読む。起動前の検証失敗では input.json がまだ無い。`input.json` の `pane` と `initial.agent_session.value` が対象の pane と旧 session ID。`herdr agent get <pane ID>` で**本人**の状態を確かめ、会話を `herdr agent read` で読む。working の間は `--source recent-unwrapped` が `agent_not_idle` で失敗するので `herdr agent read <pane ID> --source visible` を使い、idle・done なら `herdr agent read <pane ID> --source recent-unwrapped --lines 120` を使う。他の pane を探して操作しない。

stage は「実行開始」であり配信完了を保証しない。`clear`・`read`・`ship` の stage だけで再送を決めない。`state=failed|complete` なら helper は後続を送らない。`starting|running` の間は、起動時に返った PID と状態を確認し、動いていれば手動操作を重ねない。`blocked` なら承認・質問を人が解決するまで送信しない。working なら待ち、既存の担当や `/gg-ship` を二重に起動しない。

| 確認できた状態 | 次の安全な操作 |
| --- | --- |
| input.json がなく、起動前の検証失敗・log に clear 開始なし | helper は clear 未送信。handoff の存在と失敗した prerequisite を確認する。解消後、本人の新しい turn の最後にだけ helper を起動し直す |
| log に `clear` 開始が一度もなく、旧 session のまま | helper は clear を送っていない。本人の新しい turn で handoff の存在・割当の完了を再確認し、最後の操作として helper を起動し直す。idle の外側から helper を直接起動しない |
| `clear` 開始あり、旧 ID のまま・送信結果が不明 | 未配信とは断定できない。`/clear` を再送せず、会話と native session の変化を確認する。配信状態を確定できなければ人へ報告して止める |
| 新 session、handoff 未読・Read 失敗、または読込成功を現在の会話で確認できない | 入力可能な本人へ `herdr agent prompt <pane ID> "<handoff の絶対パス> だけを Read。作業・Skill 起動・再開指示の実行はせず、読込結果だけ返す" --wait --timeout 120000`。Read 成功と turn 終了を会話で確認する。失敗なら先へ進まない。手動読込では receipt は不要 |
| 現在の session の Read 成功と turn 終了を確認し、まだ `/gg-ship` が送られていない | `herdr agent prompt <pane ID> /gg-ship --wait --until working --timeout 120000` を 1 回だけ送る |
| `/gg-ship` が既に送られたことを会話で確認 | 再送しない。動作中なら待ち、入力待ちなら人へ伝える。完了・Blocker 停止ならその状態を報告する |

`read-ok` は成功の補助証拠だが session ID を保持しない。ファイルがあるだけで、さらに clear された現在の会話へ handoff が読み込まれたとは判断しない。送信したか不明な `/gg-ship` も自動再送しない。追加の手動操作は必ず前の操作の結果を確認してから行う。進捗・Blocker・再割当の可否は、復旧後の `/gg-ship` が DB と割当記録から読み直す。

復旧 command の placeholder は実値へ置換し、構造化 argv または適切な shell quote を使う。パスを含む prompt を未 escape で shell 展開させない。
