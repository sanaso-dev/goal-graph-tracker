# Document routing

Status: Active

task を始めるときにこの表を読み、Trigger に該当する行の Read を読む。該当しない行は読まない。
Read 先が正本として参照する document（個別 ADR、contract など）は続けて読む。

主要 document を追加・rename・削除したとき、または責務を変えたときは、同じ変更でこの表を更新する。

| Trigger                                                                  | Read                                                   | Authority                                                                  |
| ------------------------------------------------------------------------ | ------------------------------------------------------ | -------------------------------------------------------------------------- |
| Goal Graph の機能・データモデル・CLI・Skill の振る舞いを実装・変更する    | [../GOAL.md](../GOAL.md)                               | 設計・実装依頼書（目的、データモデル、CLI、MVP 範囲、受け入れ条件、第三者レビュー） |
| Goal・Edge・Issue 関連付け・Goal の選択・Timeline・CLI の振る舞い、エラー、DB schema を実装・変更する | [contract.md](contract.md)                             | Phase 1〜3 の意味論（状態遷移、不変条件、Issue 関連付け、ready / next、並行性、Event payload、CLI 契約）。GOAL.md より優先 |
| `/gg-ship` Skill の手順・役割分担・停止条件・引き継ぎテンプレートを変更する | [../.claude/skills/gg-ship/SKILL.md](../.claude/skills/gg-ship/SKILL.md) | `/gg-ship` の振る舞いの正本（GOAL.md §7、§12、§17、§18 を運用に落としたもの）。変更したら eval（testing.md）を実行する |
| 割当・最終 result・再割当・残存 Worktree の扱いを変更する | [../.claude/skills/gg-ship/references/root-mode.md](../.claude/skills/gg-ship/references/root-mode.md)・[../.claude/skills/gg-ship/templates/report.md](../.claude/skills/gg-ship/templates/report.md) | assignment Event と結果採用条件、役割ごとの返却対応、実行中除外 |
| 作業中に見つけて直さなかった問題の登録（Issue・`.scratch/`）を変更する | [../.claude/skills/gg-ship/references/findings.md](../.claude/skills/gg-ship/references/findings.md) | 登録する層、Issue の使用可否の判定、重複の確認、`.scratch/` の置き場、報告への載せ方 |
| 旗振り役の handoff・`/clear`・自動再開を変更する | [../.claude/skills/gg-ship/references/lead-handoff.md](../.claude/skills/gg-ship/references/lead-handoff.md) | Root モードの区切り、handoff の保存内容、本人の context 切替と再開手順 |
| document・contract・ADR を追加・rename・削除する                         | [documents-architecture.md](documents-architecture.md) | baseline との差分、ADR・contract・design の置き場                          |
| ファイルやディレクトリを追加・移動する                                   | [repository-layout.md](repository-layout.md)           | top-level directory の責務と配置規則                                       |
| component 間の依存、IO 境界、entrypoint を変える                         | [architecture.md](architecture.md)                     | runtime component、依存方向、IO 境界                                       |
| 本番 DB の構成・接続パラメータを変える、DB に接続する設定をする、`/gg-ship` と `gg` のインストール手順を変える | [deployment.md](deployment.md)                         | 本番 compose の配置、サーバー・クライアントの必要パラメータ                |
| 変更を検証する、test を追加・変更する                                    | [testing.md](testing.md)                               | 変更領域ごとの command、gate、test 環境                                    |
| 環境変数を追加する                                                       | [../.env.local.example](../.env.local.example)         | 同じ変更で項目を追加する（値は例のみ、秘密を書かない）                     |
