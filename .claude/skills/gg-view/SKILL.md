---
name: gg-view
description: Goal Graph の Root と Mini Goal の状態を表で表示する（読み取り専用、`/gg-view` で手動起動）。
disable-model-invocation: true
argument-hint: "[--all（cancelled の Mini Goal も出す）]"
allowed-tools: Bash(gg-view) Bash(gg-view *)
---

# gg-view

`gg-view` を実行し、その stdout を**そのまま** code block で表示する。表の形は script が決める（形の定義は script の docstring）。

1. 引数に `--all` があるか、ユーザーが cancelled も見たいと言ったときは `gg-view --all`、それ以外は `gg-view` を実行する。変数・`cd`・`&&` を付けない 1 つのコマンドで呼ぶ
2. 成功（exit 0）したら、stdout を加工・並べ替え・要約せずに ```text の code block で出す。表の後に説明を足さない
3. 失敗したら、stderr の 1 行（`gg-view: <CODE>: <message>`）をそのまま伝える。`PROJECT_NOT_CONFIGURED` ならリポジトリ直下に `.goalgraph.toml` が無いこと、`DB_UNAVAILABLE` なら DB に接続できないことを添える

読み取り専用。この Skill から `gg` の変更系 command、Goal の選択、担当の起動を行わない。
