# Goal Graph Tracker

[English](README.md)

**セッションや worktree をまたいでも、Claude Code が同じゴールに向かって開発を続けられる。**

Goal Graph Tracker は、[herdr](https://herdr.dev/tui/docs/) 上で動く Claude Code を前提としたセルフホスト型ツールです。`/gg-ship` でプロジェクトのゴールを検証できる単位に分け、herdr の子セッションに作業を割り当てます。計画と進捗を PostgreSQL に保存するため、別のセッションからも続きに取りかかれます。

## できること

- **完了条件を明確にする。** プロジェクトの成果を Root Goal に定め、個別に検証できる Mini Goal に分けます。
- **いま着手できる作業を把握する。** Mini Goal の依存関係を記録し、着手できるものと依存先の完了待ちのものを確認できます。
- **herdr で作業を分担する。** herdr の pane 内の Claude Code で `/gg-ship` を実行し、別々の Git worktree で作業する子セッションに Mini Goal を割り当てます。
- **途中から再開する。** 判断、ブロッカー、検証結果をタイムラインに記録します。`/gg-view` で Root Goal と Mini Goal の進捗を閲覧できます。
- **GitHub Issues とつなげる。** 既存の Issue を Mini Goal に関連付け、議論は GitHub で続けられます。

## はじめかた

1. [導入ガイド](docs/deployment.md)に沿って PostgreSQL を設定し、`gg`、`/gg-ship`、`/gg-view` をインストールします。
2. 作業対象の Git リポジトリのルートに `.goalgraph.toml` を置き、`project_id` を設定します。
3. 対象リポジトリで herdr の pane から `claude` を起動します。`/gg-ship` を実行し、実現したい状態を伝えます。

たとえば「新しく参加した開発者が、クローン直後の状態からスモークテストを通せるようにする」と伝えます。作業開始前に提案された Root Goal と Mini Goal を確認し、進捗は `/gg-view` で確認できます。
