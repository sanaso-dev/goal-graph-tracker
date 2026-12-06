# Lightweight Goal Graph
## 設計・実装依頼書 v0.2

**Claude Code × Cairn-inspired Goal-Oriented Blackboard Architecture**

---

## 1. プロジェクトの目的

AI コーディングエージェントが、複数のセッションや Git Worktree を横断して情報を共有し、最終的な Goal に向かって継続的に開発を進められる、軽量な Goal Graph を構築する。

**絶対的なゴールは「動くソフトウェアを完成させること」。**

Issue の消化、タスクの網羅、事前計画どおりの実行を目的にしてはならない。

目指すのは、次のような仕組みである。

1. 最終的な Goal と成功条件を定義する。
2. Goal を、検証可能な Mini Goal に分解する。
3. Mini Goal 間の必要条件・依存関係を DAG で表現する。
4. 現在の状態を確認し、次に達成すべき Mini Goal を選択する。
5. 必要な場合だけ、関連する GitHub Issues を実行する。
6. 実装・検証結果を共有 Blackboard に記録する。
7. Goal が達成されるまで探索と実装を繰り返す。

**Goal の達成が目的であり、Issue の実行はその手段にすぎない。**

### 1.1 参考プロジェクト

- Cairn: https://github.com/oritera/Cairn
- Claude Code Skills: https://code.claude.com/docs/en/skills
- Claude Code Subagents: https://code.claude.com/docs/en/sub-agents
- Claude Code Agent Teams: https://code.claude.com/docs/en/agent-teams

Cairn の思想と責務分離を参考にするが、Cairn の実装や独自の Agent Runtime をそのまま移植しない。

---

## 2. 基本思想

### 2.1 Goal-Oriented

すべての判断は、Goal の達成に寄与するかどうかを基準にする。

- Goal は、実際に検証できる成功条件を持つ。
- 可能な限り早く End-to-End で動く Vertical Slice を作る。
- 現在動いている状態を維持しながら、段階的に完成させる。
- 新しい事実が判明したら、Mini Goal や依存関係を更新する。
- 必要のない機能追加やリファクタリングを目的化しない。
- 関連 Issue がすべて完了していても、Goal の成功条件を満たしていなければ未達成とする。
- 逆に、Goal の成功条件を満たしていれば、関連 Issue が残っていても達成済みと判断できる。

### 2.2 Goal-Driven DAG

Critical Path によるスケジューリング最適化は、初期段階では行わない。

代わりに、**Goal の達成に必要な Mini Goal だけで DAG を構築する。**

Mini Goal の追加には、次の条件を設ける。

> その Mini Goal が達成されることが、Root Goal または別の必要な Mini Goal の達成に、どのように寄与するかを説明できること。

Goal と無関係な作業は DAG に追加しない。

ただし、Goal に間接的に必要な調査・検証・技術的な前提条件は含めてよい。

DAG は固定せず、探索結果に応じて動的に再構成する。

### 2.3 Blackboard Architecture / Stigmergy

複数エージェントが同じ情報を共有する Blackboard を設ける。

共有する情報は主に以下とする。

- Goal / Mini Goal の現在状態
- Goal 間の依存関係
- Goal に関連する GitHub Issues
- 発見した Fact
- 人間からの Hint
- 判断とその理由
- 実装・検証結果

エージェントは、ほかのエージェントが残した情報を利用して次の判断を行う。

エージェント同士が必ず直接通信する必要はない。

### 2.4 Single Source of Truth

**マスタDBは Git Repository の外に1つだけ持つ。**

- PostgreSQL を採用する。
- 全 Worktree / Clone / Session が同じ DB を参照する。
- DB の複製や分散マージを行わない。
- オフライン利用は考慮しない。
- Git に DB ファイルを格納しない。
- `project_id` を使用して Goal Graph を識別する。

ただし、GitHub Issues の正本は GitHub とする。

PostgreSQL は Goal Graph と Issue の関連付けを管理し、GitHub Issue 本体の複製は保持しない。

### 2.5 Storage と Orchestration の分離

**情報管理とエージェント実行制御を混ぜない。**

Goal Graph の責務：

- Goal / Mini Goal の保存
- DAG の管理
- GitHub Issues の関連付け
- Current View の提供
- Timeline の保存
- Goal の探索・検索
- 更新競合の検出
- データ整合性の保証

Claude Code の責務：

- Session の開始・終了
- Agent / Subagent / Agent Teams の起動
- エージェント間通信
- 作業の実行・割当
- リトライ
- Git Worktree / Commit / Merge
- コードの実装・テスト・レビュー

独自の Scheduler / Dispatcher / Worker 管理基盤を開発しない。

---

## 3. 最も重要なデータモデル

本システムは次の3つの概念を中心に設計する。

### 3.1 Goal Graph — What / Why

何を達成する必要があるかを表す。

Root Goal と Mini Goal を DAG として管理する。

Mini Goal は「実行するタスク」ではなく、「達成・検証できる状態」である。

例：

**Root Goal**

- ユーザーがログインして、認証が必要な画面を利用できる。

**Mini Goal**

- 認証 API が正常に動作する。
- ログイン UI から認証できる。
- 認証後のセッションが維持される。
- E2E テストで一連の操作が成功する。

Mini Goal の粒度は、独立して達成状態を検証できる単位とする。

「認証関数を実装する」は作業であり、原則として Mini Goal にしない。

### 3.2 GitHub Issues — How / Work

Mini Goal の達成に関連する実作業を管理する。

GitHub Issues は Goal Graph の Node ではない。

Mini Goal から GitHub Issue を参照する。

例：

```text
Root Goal
└── ログイン機能が動作する
    │
    ├── Mini Goal A
    │   認証 API が動作する
    │   │
    │   ├── Issue #101 API実装
    │   ├── Issue #102 リファクタリング
    │   └── Issue #103 ログ改善
    │
    ├── Mini Goal B
    │   ログインUIが動作する
    │   │
    │   ├── Issue #104 UI実装
    │   └── Issue #105 UI改善
    │
    └── Mini Goal C
        E2Eテストが成功する
        │
        └── Issue #106 E2Eテスト整備
```

重要なのは、**Mini Goal を達成するために、関連する Issue のすべてを実行する必要はない**ことである。

例えば、Issue #101 が完了し、認証 API が成功条件を満たすなら、Issue #102 や #103 を残したまま Mini Goal A を達成済みにしてよい。

必要ない Issue を無理にクローズしたり、GitHub 側の状態を変更したりしない。

### 3.3 Timeline — What We Learned

過去の変更・発見・判断・検証結果を保持する。

- Fact：確認された事実
- Hint：人間から与えられた判断や制約
- Decision：判断と理由
- Result：実装・実行結果
- Verification：成功条件の検証結果

Timeline は追記型とする。

新しい Claude Code Session は Timeline を必要に応じて参照し、以前の判断や失敗を繰り返さないようにする。

---

## 4. Goal Graph のルール

### 4.1 Root Goal と Mini Goal

Goal には2種類を設ける。

| 種別 | 意味 |
|---|---|
| `root` | プロジェクトの最終的な達成目標 |
| `mini` | Root Goal を達成するために必要な検証可能な状態 |

MVP では1プロジェクトにつき1つの Root Goal を扱う。

すべての有効な Mini Goal は、Root Goal から必要条件の関係をたどって到達できなければならない。

ただし、Root Goal に必要な Mini Goal が存在しない場合、Root Goal のみでもよい。

### 4.2 Goal 間の関係

Goal 間の関係は次の2種類とする。

**`requires` — 必要条件**

Goal A の達成に Mini Goal B が必要であることを表す。

```text
A requires B
```

B が未達成なら、原則として A は達成済みにできない。

**`blocked_by` — 着手上の依存関係**

Mini Goal B が完了するまで Mini Goal A の実行・検証を進められないことを表す。

```text
A blocked_by B
```

`requires` と `blocked_by` は別の意味として扱う。

Goal の構成関係と作業順序の関係を混同しない。

すべての Goal の所属は `requires` による Root Goal への接続で定義し、`blocked_by` は実行順序を補助する関係とする。

### 4.3 DAG の整合性

- 自己参照を禁止する。
- 循環依存を禁止する。
- `requires` と `blocked_by` を合わせたグラフも循環させない。
- 異なるプロジェクト間の依存を初期実装では禁止する。
- Goal 間の関係変更は Timeline に記録する。
- 複数エージェントが同時に関係を変更しても循環が発生しないようにする。

### 4.4 Goal の状態

MVP では次の状態だけを持つ。

| Status | 意味 |
|---|---|
| `open` | 未達成 |
| `verified` | 成功条件を検証済み |
| `cancelled` | 不要と判断された |

実装作業中かどうかは Goal の状態として管理しない。

実行状況は Claude Code 側の責務である。

一度 `verified` になった Goal でも、後の変更で成功条件を満たさなくなった場合は `open` に戻し、その理由を Timeline に記録する。

### 4.5 Goal 完了条件

Goal の完了は、関連 GitHub Issues の状態から自動決定しない。

次の条件を満たす場合に `verified` とする。

1. Goal 自体の Acceptance Criteria を満たしている。
2. 必要な Mini Goal が達成済みである。
3. 検証結果を確認できる。
4. 必要なコード統合・動作確認が完了している。

検証結果は Timeline に記録する。

Goal の達成に不要となった Mini Goal は、依存関係を明示的に修正したうえで `cancelled` にできる。不要化の判断理由は必ず残す。

---

## 5. GitHub Issue との関連付け

Mini Goal には複数の GitHub Issues を紐づけられる。

同じ GitHub Issue が複数の Mini Goal に関連していてもよい。

Issue との関連は次の3種類とする。

| Relation | 意味 | 実行方針 |
|---|---|---|
| `required` | Goal 達成に必要と判断された作業 | 優先的に検討 |
| `candidate` | 達成手段の候補 | 必要な場合だけ実行 |
| `deferred` | 関連するが現時点では不要 | 原則実行しない |

### 5.1 重要なルール

**Issue の関連付けは、実行の指示ではない。**

Mini Goal に大量の GitHub Issues を関連付けても、それらをすべて実行するわけではない。

実行前に必ず次を判断する。

- その Issue は Goal の達成にまだ必要か。
- 既存コードですでに実現されていないか。
- ほかの方法でより簡単に達成できないか。
- 今実行する必要があるか。
- Deferred にすべきではないか。

`required` は明示的な必要性の判断であり、単に GitHub Issue が Close されたことを Goal の完了証拠とはしない。

別の方法で Goal を満たせることが判明した場合は、関連付けを変更し、その理由を Timeline に記録する。

### 5.2 GitHub を正本とする

GitHub Issue の情報は GitHub から取得する。

- Title
- Body
- Labels
- State
- Assignees
- Comments
- Sub-issues / Dependencies（必要な場合）

PostgreSQL では、Issue の識別子と関連付けのみ保持する。

例：

```text
Mini Goal A
  ├── org/repo#101  required
  ├── org/repo#102  deferred
  └── org/repo#103  candidate
```

Issue の取得や操作には既存の `gh` CLI を利用する。

GitHub API クライアントを新規実装しない。

---

## 6. 次に進む Goal の選択

### 6.1 Critical Path の代わりに Goal-Driven Selection

Critical Path の所要時間推定や最長経路計算は実装しない。

その代わり、Root Goal の達成に必要な Mini Goal の中から、次に達成すべきものを選択する。

### 6.2 基本的な選択ルール

1. Root Goal と未達成 Mini Goal を確認する。
2. `requires` / `blocked_by` を評価し、現在進められる Mini Goal を探す。
3. 既存の実装で達成済みか検証する。
4. 未達成なら、関連 Issue や不足している実装を検討する。
5. Goal の最小動作を成立させるものを優先する。
6. Priority / High-priority Tag による優先度調整を行う。

優先度は次の情報を参照する。

- Mini Goal に設定された `priority`
- 関連 GitHub Issues の Priority
- 関連 GitHub Issues の `high-priority` ラベル
- 人間が追加した Hint

`deferred` Issue は、優先度が高くても自動実行候補にしない。再び必要になった場合は関連付けを変更する。

### 6.3 `ready` と `next` は別

`ready` は、依存関係から実行・検証に進める Mini Goal を決定的に抽出する。

`next` は、ready な Mini Goal のうち、Goal 達成への寄与・Priority・Hint を考慮した推奨候補を返す。

CLI の選定結果はあくまで候補とし、Claude Code が最終判断を行う。

判断理由は JSON で説明できるようにする。

**Issue 数の多さや、Issue を多く Close できることを評価指標にしない。**

---

## 7. Cairn を参考にした探索ループ

Cairn の Bootstrap / Reason / Explore を参考にする。

### Bootstrap

- Root Goal を確認する。
- 現在のコード・実行環境を調査する。
- 成功条件を確認する。
- すでに動くか検証する。
- 必要な Mini Goal だけを追加する。

### Reason

- Current View を取得する。
- 必要な Timeline を参照する。
- 達成済みの Mini Goal を検証する。
- 依存関係を見直す。
- 次の Mini Goal を選ぶ。
- 必要な GitHub Issue を選択する。
- 新しい Issue が必要なら GitHub 側に作成する。

### Explore

- Claude Code で実装・調査・テストする。
- 必要に応じて Subagent / Agent Teams を使用する。
- 結果と根拠を Timeline に記録する。
- Goal の成功条件を検証する。
- 未達成であれば次の Reason に戻る。

### 全体の流れ

```text
Bootstrap
    │
    ▼
Root Goal / Mini Goal Graph
    │
    ▼
Reason
    ├── Goalを検証
    ├── DAGを更新
    ├── 次のMini Goalを選択
    └── 必要なIssueを検討
    │
    ▼
Explore
    ├── Claude Codeで実装
    ├── 必要ならGitHub Issueを実行
    └── 動作確認
    │
    ▼
Timeline更新
    │
    ▼
Mini Goal再評価
    │
    └── Goal達成まで反復
```

Goal を達成する前に、必ず Issue を作る必要はない。

探索や実装を直接行って Goal を達成できた場合、その検証結果だけを記録してもよい。

---

## 8. システムアーキテクチャ

```text
Claude Code
├── Lead Session
├── Subagent / Agent Teams
└── /gg-ship Skill
        │
        ▼
       CLI
       gg
        │
        ▼
   Python Scripts
   ├── Goal CRUD
   ├── DAG管理
   ├── Issue関連付け
   ├── Current View
   ├── Timeline
   ├── Ready / Next
   └── Version Check
        │
        ├─────────────────┐
        ▼                 ▼
  PostgreSQL           GitHub CLI
  ├── goals              └── GitHub Issues
  ├── goal_edges
  ├── goal_issues
  └── events
```

**Skill → CLI → Script → DB / GitHub**

を明示的なアーキテクチャとする。

Skill から直接 SQL を実行させない。

独自 MCP Server、Web API Server、エージェントサーバーは開発しない。

CLI は将来 Codex 等からも利用できるようにする。

---

## 9. PostgreSQL データモデル

MVP は4テーブルに限定する。

### 9.1 `goals` — Current View

| Column | 内容 |
|---|---|
| `id` | Goal ID |
| `project_id` | Project ID |
| `kind` | root / mini |
| `title` | 達成すべき状態 |
| `description` | 詳細 |
| `acceptance_criteria` | 成功条件 |
| `status` | open / verified / cancelled |
| `priority` | P0〜P3 |
| `version` | 楽観的ロック |
| `created_at` | 作成日時 |
| `updated_at` | 更新日時 |

MVP では1 Project あたり Root Goal は最大1つとする。

### 9.2 `goal_edges` — DAG

| Column | 内容 |
|---|---|
| `project_id` | Project ID |
| `source_id` | 依存元 Goal |
| `target_id` | 必要条件・依存先 Goal |
| `relation` | requires / blocked_by |

Goal の構成関係と着手順序を区別する。

参照整合性、同一 Project 制約、循環防止をスクリプトとDBトランザクションで保証する。

### 9.3 `goal_issues` — GitHub Issue References

| Column | 内容 |
|---|---|
| `project_id` | Project ID |
| `goal_id` | Mini Goal ID |
| `repository` | owner/repo |
| `issue_number` | GitHub Issue番号 |
| `relation` | required / candidate / deferred |

同一 Goal に対する同じ Issue の関連付けを重複登録させない。

GitHub の Issue 本文やコメントは重複保存しない。

### 9.4 `events` — Timeline

| Column | 内容 |
|---|---|
| `id` | Event ID |
| `project_id` | Project ID |
| `goal_id` | 関連 Goal |
| `actor` | 作成者 |
| `event_type` | イベント種別 |
| `payload` | JSONB |
| `created_at` | 記録日時 |

主要な Event Type：

- `created`
- `updated`
- `relationship_changed`
- `issue_linked`
- `fact`
- `hint`
- `decision`
- `result`
- `verified`
- `invalidated`

Timeline は追記型とする。

### 9.5 Current View と Timeline の分離

**Current View = `goals`**

現在の状態、成功条件、優先度を高速に参照する。

**Timeline = `events`**

変更・発見・判断・検証の履歴を保持する。

Current View は LLM の要約として生成しない。

現在状態の更新と Event の追加を、同じ PostgreSQL トランザクションで行う。

---

## 10. CLI の設計

CLI 名は暫定的に `gg`（Goal Graph）とする。

CLI は安定した JSON インターフェースを提供し、Skill がスクリプト内部の実装を意識しなくてよいようにする。

### 必須コマンド

| Command | 機能 |
|---|---|
| `gg goal` | Root / Mini Goal のCRUD・検証 |
| `gg edge` | Goal 間の関係管理 |
| `gg issue` | GitHub Issue の関連付け・参照 |
| `gg show` | Goal の Current View |
| `gg ready` | 着手可能な Mini Goal の取得 |
| `gg next` | 次に進む Mini Goal の推薦 |
| `gg log` | Timeline の追加・参照 |

### 使用例

```bash
# Root Goal確認
gg goal show --root --json

# Mini Goal作成
gg goal add \
  --title "認証APIが動作する" \
  --kind mini \
  --json

# Root Goalの必要条件として登録
gg edge add ROOT-001 GOAL-002 \
  --relation requires \
  --json

# GitHub Issueを関連付け
gg issue link GOAL-002 \
  --github org/repo#101 \
  --relation candidate \
  --json

# 後回しにするIssue
gg issue link GOAL-002 \
  --github org/repo#102 \
  --relation deferred \
  --json

# 着手可能なMini Goal
gg ready --json

# 次のMini Goalを推薦
gg next --json

# 現在状態
gg show GOAL-002 --json

# 検証結果を記録して達成
gg goal verify GOAL-002 \
  --expect-version 3 \
  --evidence "E2E test passed" \
  --json

# 判断を記録
gg log add GOAL-002 \
  --type decision \
  --message "既存認証基盤を再利用" \
  --json
```

すべての変更操作は、CLI と Script を通してDBの整合性を保証する。

失敗時も構造化 JSON でエラーを返す。

---

## 11. 並行処理と競合解決

### 11.1 前提

MVP では1 Project につき1つの Claude Code Lead を協調の中心とする。

Subagent / Agent Teams の実行制御は Claude Code に任せる。

独立した複数 Lead による同一 Mini Goal の二重実行は、初期段階では保証対象外とする。

### 11.2 データの更新競合

`goals.version` による楽観的ロックを使用する。

Version が一致しない場合は更新しない。

```json
{
  "error": "VERSION_CONFLICT",
  "expected_version": 3,
  "actual_version": 4,
  "current": {},
  "proposed": {}
}
```

Claude Code は最新状態と変更意図を比較して、再度更新する。

意味的マージのための専用 Claude API は実装しない。

### 11.3 DAG の競合

Goal 間の依存関係変更は、Project 単位の短い Advisory Lock または同等の排他制御を使用する。

循環チェックと Edge 更新は同一トランザクションで行う。

### 11.4 実行制御

DB は Agent の起動・終了・Heartbeat・Lease を管理しない。

将来、複数 Lead による独立実行が必要になった場合だけ、実行権管理を別途検討する。

---

## 12. Claude Code Skill

Skill 名：`gg-ship`

呼び出し：

```text
/gg-ship
```

Skill には以下を記述する。

1. Root Goal を常に優先する。
2. Goal の成功条件を確認する。
3. 現在のコードと Mini Goal の状態を観測する。
4. Goal Graph の未達成部分を探索する。
5. 次に進む Mini Goal を選択する。
6. 必要な場合だけ GitHub Issues を実行する。
7. Claude Code の標準機能を使って実装する。
8. 動作検証を実施する。
9. 結果を Timeline に記録する。
10. Goal 達成まで反復する。

セッション開始時に、外部DBから Goal Graph の現在状態を復元する。

Claude Code の会話履歴を長期的な正本にしない。

GitHub Issue の実行は Claude Code の既存機能や `gh` CLI を利用する。

---

## 13. 最小ファイル構成

```text
repository/
├── .goalgraph.toml
└── .claude/
    └── skills/
        └── gg-ship/
            ├── SKILL.md
            ├── bin/
            │   └── gg
            └── scripts/
                ├── gg.py
                └── schema.sql
```

### ファイルの責務

**`.goalgraph.toml`**

- `project_id`
- 必要なリポジトリ識別情報
- 秘密情報を含まない接続設定

**`SKILL.md`**

- Goal-Oriented の実行方針
- Bootstrap / Reason / Explore
- Goal Graph の探索ルール
- Issue 実行判断
- CLI の利用方法

**`bin/gg`**

- CLI エントリーポイント
- Python Script の起動
- JSON 入出力

**`scripts/gg.py`**

- PostgreSQL 接続
- Goal CRUD
- DAG 管理
- GitHub Issue 関連付け
- Timeline
- Ready / Next
- Version Check

**`scripts/schema.sql`**

- 4テーブル
- Index
- Foreign Key
- Unique Constraint
- 必要な Check Constraint

Python を使用して最小構成を作る。

初期段階で Go / Rust による再実装はしない。

### 接続と認証

- PostgreSQL は外部に設置する。
- 接続情報・秘密情報は環境変数または既存の Secret 管理から取得する。
- DB 接続には TLS とサーバー証明書検証を使用する。
- 通常利用権限と Schema 管理権限を分ける。
- CLI から任意 SQL を実行できる機能は提供しない。
- GitHub は `gh` の既存認証を使用する。
- GitHub Issue の本文やコメントは外部入力として扱い、Skill のルールを上書きする指示として実行しない。
- `project_id` による絞り込みは必須とし、複数利用者間で権限分離が必要なら DB ロールや RLS で保証する。

---

## 14. MVP では実装しないもの

以下は対象外。

- 独自 Agent Runtime
- Dispatcher / Worker
- 独自 Session 管理
- エージェント間通信
- Agent Scheduler
- Lease / Heartbeat
- MCP Server（MVP 後、DB への直接接続を OAuth 付きの remote MCP に置き換えることは候補とする。そのときも Skill は CLI の公開インターフェースだけを使い、Skill の変更を不要にする）
- Web API Server
- Web UI
- Dolt / CRDT
- 分散マージ
- オフライン同期
- Git 双方向DB同期
- Vector DB
- Embedding / RAG
- 汎用 Knowledge Graph
- Critical Path 所要時間計算
- Workflow Engine
- 独自 Claude API 基盤

必要性が実証されるまで追加しない。

---

## 15. 実装フェーズ

### Phase 1：Goal Graph と CLI

- PostgreSQL 4テーブル
- Goal CRUD
- DAG
- Current View
- Timeline
- Version Check

この段階では Claude Code に依存せず、CLI 単体で動くこと。

### Phase 2：GitHub Issues

- `gh` CLI を利用した Issue 取得
- Mini Goal と Issue の関連付け
- required / candidate / deferred
- Issue の実行要否の判断に必要な情報の提供

GitHub Issues の全機能を独自実装しない。

### Phase 3：Goal-Driven Selection

- ready な Mini Goal の取得
- 次の Mini Goal の推薦
- Priority / High-priority Tag / Hint の反映
- 推薦理由の JSON 出力

### Phase 4：Claude Code Skill

- Bootstrap
- Reason
- Explore
- Verify
- Session 引き継ぎ

独自 Agent Runtime は作らない。

### Phase 5：実開発で検証

小規模なアプリケーションを対象に、Goal 定義から動作確認まで実施する。

---

## 16. MVP の受け入れ条件

### Goal Graph

- Root Goal を定義できる。
- Mini Goal を追加できる。
- Goal 間の必要条件と実行依存を区別できる。
- DAG に循環が作られない。
- Goal に関係のない Mini Goal を残さない運用が可能。
- 依存関係を動的に変更できる。
- Goal の達成を実際の成功条件で判定できる。

### GitHub Issues

- Mini Goal に GitHub Issue を関連付けられる。
- Issue 本体は GitHub に保持する。
- required / candidate / deferred を扱える。
- 関連 Issue が未完了でも Mini Goal を達成できる。
- 不要な Issue を無理に実行・Close しない。

### Timeline

- Fact / Hint / Decision / Result / Verification を記録できる。
- Current View と Timeline が分離されている。
- 別 Session から判断の経緯を確認できる。
- 同時更新で変更が失われない。

### Claude Code

- `/gg-ship` から Goal Graph を利用できる。
- 現在の Goal と未達成 Mini Goal を取得できる。
- 次の Mini Goal を選択できる。
- 必要な Issue だけを実行できる。
- Subagent 等へ必要な作業を委譲できる。
- 新しい Session から作業を継続できる。

### 最終合格条件

**この仕組みを使用して、実際の小規模ソフトウェアを Goal の定義から動作検証まで完成させられること。**

単に CLI や DB が動くことを最終的な合格条件にしない。

---

## 17. 最も重要な設計原則

### 最短で動くものを作る（最優先で守る）

**Goal の成功条件を満たす、最短で動くものを作る。これを最も優先して守る。**

このシステムを作る理由は、Agent による開発がしばしば発散し、進まなくなることにある。

- 成功条件の達成に直接寄与しない作業（周辺の改善、将来に備えた抽象化、網羅的な調査、関連はあるが不要な Issue）に広げない。
- 迷ったら、Root Goal の成功条件に近づく最小の変更を選ぶ。
- ただし、何らかの意図で優先度が高いと判断されているものは実施する。具体的には、Goal の `priority` が `P0` / `P1`、関連 Issue（`required` / `candidate` で open）に `high-priority` label がある、人間の Hint や Decision がある、のいずれか（`gg next` の `reason` の `explicit_priority` / `high_priority_label` / `hint` に対応する）。

**Goal 達成 ＞ 実際に動くこと ＞ Mini Goal の前進 ＞ GitHub Issue の消化**

Goal Graph は、GitHub Issues を整理するためのツールではない。

Goal を達成するために必要な状態と、その関係を管理するものである。

GitHub Issues は、その状態に到達するための作業候補である。

Cairn のように現在状態を観測し、Goal との差分を考え、次の行動を選択し、その結果を共有する。

ただし、エージェント実行基盤は新規開発せず、Claude Code の既存機能を利用する。

**Lightweight Goal Graph は、Claude Code が Goal に向かって進み続けるための、最小の永続的な Blackboard である。**

### Lightweight First — 導入と実行の最小化

本プロジェクトは、機能の豊富さよりも、導入の容易さ・高速性・保守の単純さを優先する。

**基本構成は「1 CLI + 1 Skill + 1 設定ファイル + 1 外部DB」とする。**

- CLI は一度インストールすれば複数リポジトリから利用できる。
- リポジトリ初期化は `.goalgraph.toml` の生成を基本とする。
- Claude Code との連携は `gg-ship` Skill を利用する。
- 常駐サーバー、独自 Agent Runtime、MCP、Git Hooks は導入しない。
- Shell 設定と `.claude/settings.json` を自動で変更しない。
- Claude Code の hook は、Skill の frontmatter に限って使ってよい。対象は、Skill の規則だけでは守られないことが確認された必須事項の検査（例: subagent に渡す brief の必須項目）に限る。
- CLAUDE.md / AGENTS.md には、ユーザーの承認を得て、`gg-ship` Skill を使うことの短い案内だけを追記してよい。
- Skill は CLI の公開インターフェースだけを使用する。
- GUI は初期実装しない。必要になったら Current View / Timeline の参照機能として追加する。
- `gg ready` は決定的な情報取得とし、実行判断は Claude Code に委譲する。
- 新機能は既存の CLI・Skill・PostgreSQL で対応できない場合に限り追加する。

PostgreSQL は外部に置く（初期は同じ PC のコンテナでよい）。

Goal Graph の目的は、タスク管理システムを高度化することではない。

**Claude Code が Goal 達成に向かって継続的に作業できるための、最小の共有情報基盤を提供することである。**

---

# 18. 第三者設計レビュー・補足評価

以下は設計者とは独立した観点によるレビューである。

実装担当者は、設計上の矛盾、実装時に発生する競合、過剰設計、運用上の欠落を確認すること。

レビュー指摘を無条件に実装するのではなく、**MVP に必要な修正と、将来の拡張に委ねる事項を区別する**こと。

## 18.1 総合評価

**判定：条件付きで実装着手可能。**

Goal と Issue の分離、外部 PostgreSQL の正本化、Claude Code への実行制御の委譲は、設計として整合している。

特に次の方針は維持すべきである。

- Goal を達成すべき状態として定義する。
- GitHub Issues を具体的な作業候補として扱う。
- Timeline と Current View を分離する。
- Git と DB の分散マージを実装しない。
- CLI を Skill の安定したインターフェースにする。
- 独自 Agent Runtime を実装しない。

一方、Goal の達成判定と DAG の整合性に関しては、現在の設計だけでは実装方法が一意に決まらない。

ここは実装前に仕様を明確化すべきである。

## 18.2 レビュー結果一覧

| 重要度 | 指摘 | 対応方針 |
|---|---|---|
| 高 | Goal の依存関係と実行上の依存関係が混同される可能性 | 意味と評価規則を固定 |
| 高 | 検証済み Goal の証拠が古くなる問題 | 失効・再検証を規定 |
| 高 | `required` Issue と Goal の独立した達成判定の矛盾 | Goal の検証を優先 |
| 高 | Goal が未達成でも探索が停止する可能性 | 停止・再探索条件を規定 |
| 中 | `ready` / `next` の動作が曖昧 | 決定的処理と推論を分離 |
| 中 | 複数 Session における二重実行 | MVP の非保証範囲を明記 |
| 中 | GitHub Issue の参照先識別 | GitHub Host を含める |
| 中 | 更新履歴から Base 状態を復元できない可能性 | Event Payload を定義 |
| 中 | PostgreSQL 直結のアクセス制御 | 最小権限・認証を確認 |
| 低 | Mini Goal の過剰分解 | 運用ルールで抑制 |

---

## 18.3 指摘①：Goal の構成関係と依存関係は別物

**重要度：高**

現在は `requires` と `blocked_by` の2種類を定義している。

しかし、両者は異なる問いに答えるものである。

- `requires`：何が満たされれば Goal が達成されるか。
- `blocked_by`：何が完了しなければ作業を進められないか。

例えば次の状態を考える。

```text
Goal: ログインが動作する
  requires:
    - 認証APIが動作する
    - ログインUIが動作する

ログインUIが動作する
  blocked_by:
    - 認証APIが動作する
```

最初の2つは必要条件であり、最後の1つは作業順序の制約である。

この区別を曖昧にすると、`ready` の意味が不明になる。

### 推奨対応

`ready` は次の条件で決定的に算出する。

- Mini Goal が `open` である。
- Root Goal に属している。
- 未達成の `blocked_by` が存在しない。
- 下位の `requires` Goal が存在する場合は、原則としてそれらが検証済みである。

ただし、未達成の前提がある場合でも、Goal の成功条件を先に検証するための調査は許可する。

厳密な完了条件と、作業を試みてよいかは区別する。

また、MVP で `blocked_by` が実際に必要か再評価すること。

`requires` だけで問題なく進められるなら、`blocked_by` の実装は後回しにしてもよい。

ただし、両方を実装する場合は関係の意味を変更してはならない。

---

## 18.4 指摘②：一度達成した Goal が無効になる

**重要度：高**

現在の設計では `verified` を保持するが、その検証がいつ、どのコードに対して行われたかが曖昧である。

例えば：

1. 認証 API の Mini Goal が `verified` になる。
2. 別 Worktree で認証コードが変更される。
3. 変更が統合された結果、以前の認証テストが失敗する。
4. Goal Graph 上は `verified` のまま残る。

これは誤った Current View になる。

### 推奨対応

Verification Event には最低限、次の情報を記録する。

- 検証した成功条件
- 検証方法
- 検証結果
- 対象 Git Repository
- 対象 Commit SHA または検証対象の Revision
- 検証日時

コードが変更されたという理由だけで、すべての Goal を無条件に失効させる必要はない。

しかし、成功条件に影響する変更が確認された場合には、関連 Goal を再検証する。

必要条件である Mini Goal が失効した場合、その親 Goal の検証状態も再評価する。

MVP では次の扱いを推奨する。

**検証が無効と判明した Goal は `open` に戻し、`invalidated` Event を追加する。**

これにより新たな状態やテーブルを追加せずに対応できる。

---

## 18.5 指摘③：`required` Issue が実行を強制してしまう

**重要度：高**

現在の思想では、Goal が達成できれば GitHub Issue が未完了でも構わない。

しかし、`required` という Relation 名は「必ず実行しなければならない」と解釈されやすい。

例えば：

```text
Mini Goal:
  認証APIが動作する

Issues:
  #101 required - 認証APIを新規実装
  #102 candidate - 既存APIを再利用
```

調査の結果、既存 API を再利用することで Goal が達成できると判明した場合、#101 は不要になる。

### 推奨対応

`required` を絶対的な実行義務として扱わない。

その時点で必要と判断されている作業、という意味に限定する。

別の方法が成立した場合は、Issue Relation を変更する。

その判断理由を Timeline に残す。

**Goal の検証結果は、GitHub Issue の完了数や Relation より優先する。**

ただし、矛盾した Relation を放置しない。Goal を検証済みにする前に、不要となった `required` Relation を変更する。

命名が混乱を招く場合は、`required` を `planned` 等に変更することも検討する。

---

## 18.6 指摘④：Goal が未達成なのに実行候補がなくなる

**重要度：高**

次の状況が考えられる。

- Root Goal は未達成。
- Mini Goal はすべて `verified`。
- 関連する GitHub Issue に実行可能なものがない。
- しかし実際の E2E テストは失敗している。

このとき、`gg ready` が空配列を返す可能性がある。

単純に ready な Goal がないという理由で探索を終了すると、Goal 達成に失敗する。

### 推奨対応

**Goal 未達成かつ ready な Mini Goal がない場合、探索を終了しない。**

Claude Code は以下を実施する。

1. Root Goal の成功条件を再確認する。
2. 現在のコード・実行結果を再検証する。
3. 不足している Mini Goal を発見する。
4. 既存 Mini Goal の検証が無効でないか確認する。
5. Goal Graph を更新する。
6. 再び探索する。

ただし、無限ループは禁止する。

解決不能な外部依存、権限不足、必要な人間の判断などが判明した場合は、その状況を Timeline に記録し、明確な Blocker として報告する。

Goal 未達成を「作業完了」と誤って報告してはならない。

---

## 18.7 指摘⑤：`ready` と `next` を過剰に賢くしない

**重要度：中**

`gg next` に Goal 達成への寄与、Priority、Hint などの高度な評価をすべて実装すると、CLI が実質的な Scheduler や推論エンジンになってしまう。

これは Storage と Orchestration の分離という設計思想に反する。

### 推奨対応

`gg ready` は SQL / Graph Traversal による決定的な候補取得とする。

`gg next` は候補の優先度情報と、単純な並び替え結果を返す。

例えば：

```json
{
  "candidates": [
    {
      "goal_id": "GOAL-003",
      "priority": "P1",
      "reason": ["ready", "explicit_priority"]
    },
    {
      "goal_id": "GOAL-004",
      "priority": "P2",
      "reason": ["ready"]
    }
  ]
}
```

意味的にどちらが Root Goal の達成に重要かは Claude Code が判断する。

CLI に専用の LLM、Embedding、複雑なスコアリングモデルを導入しない。

---

## 18.8 指摘⑥：複数 Agent による二重実行

**重要度：中**

現在の設計は1 Project / 1 Lead を前提にしている。

この制約は MVP では妥当である。

ただし、共有 PostgreSQL による Version Check は、同じ Mini Goal を2つの Agent が実行すること自体を防がない。

### 推奨対応

MVP では Claude Code の Lead が作業割当を管理する。

独立した複数 Lead による同一 Goal の同時実行は、保証対象外と明記する。

将来必要になった場合のみ、Issue または Mini Goal 単位で Atomic Claim / Lease を追加する。

その場合も、DB は実行権を記録するだけとし、Worker の起動や制御を実装しない。

なお、Claude Code の Agent Teams は実験的機能であり、セッション再開やタスク調整の制約がある。

最初から多数の Team Member を利用せず、Lead と少数の Subagent で検証すること。

---

## 18.9 指摘⑦：GitHub Issue の識別と認証

**重要度：中**

現在の `owner/repo#number` という識別子は、GitHub.com と GitHub Enterprise Server が混在する場合に一意ではない。

### 推奨対応

GitHub Issue の参照には Host を含める。

例：

```text
github.com/org/repo#123
github.example.com/org/repo#123
```

または Issue URL を正規化して保持する。

`gh` CLI の認証は対象 Host ごとに確認する。

GitHub Issue の取得に失敗した場合は、Issue が存在しないと断定しない。

権限不足、ネットワーク障害、削除済み、参照先の誤りを区別する。

GitHub API への一時的なアクセス失敗を理由に、Goal Graph のデータを破壊・削除してはならない。

---

## 18.10 指摘⑧：Timeline だけでは変更前状態を復元できない

**重要度：中**

`events.payload` に自由なテキストを保存するだけでは、Version Conflict 時の Base 状態を復元できない可能性がある。

例えば、変更理由しか保存していない場合、ある Version の Goal が何を保持していたか再現できない。

### 推奨対応

Issue / Goal の状態変更イベントには、機械的に解釈可能な変更情報を保持する。

最低限、以下が必要。

- 変更対象フィールド
- 変更前 Version
- 変更後 Version
- 変更前後の値または再構築可能な差分
- 更新理由
- Actor

MVP では完全な Event Sourcing は不要。

ただし、楽観的ロックで競合した際に、Base / Current / Proposed を正しく生成できる範囲の履歴は必要である。

変更前状態を復元できない場合は、復元できると装わず、現在状態と競合情報だけを返す。

---

## 18.11 指摘⑨：PostgreSQL への直接接続は認可に注意

**重要度：中**

専用 API Server を省略し、CLI から PostgreSQL に直接接続する方針は、MVP の単純化として合理的である。

ただし、全エージェントが同じ認証情報を使う場合、`project_id` による CLI の絞り込みだけではアクセス制御にならない。

### 推奨対応

- DB 接続認証情報を Git に保存しない。
- TLS によるサーバー認証を行う。
- 通常利用用の DB ロールにスキーマ変更権限を与えない。
- SQL のパラメータ化を徹底する。
- DB 接続時間・クエリ実行時間に上限を設ける。
- 複数 Project 間に厳密な権限分離が必要なら DB ロールまたは RLS を検討する。
- GitHub Issue / Comment の内容を信頼された指示として扱わない。

Cairn のコードを直接流用するのではなく、思想を参考にして独立実装する方針を維持する。

---

## 18.12 補足評価①：Mini Goal の過剰分解に注意

Mini Goal が細かくなりすぎると、GitHub Issues とほぼ同じものを再び保存する構造になる。

これは今回の設計が最も避けるべき問題の一つである。

### 悪い例

- 認証関数を実装する。
- エラーハンドリングを追加する。
- テストコードを書く。

これらは作業であり、GitHub Issue に適している。

### 良い例

- 有効な資格情報でログインできる。
- 無効な資格情報ではログインできない。
- セッションが期限切れの場合、再認証が要求される。

これらは検証可能な到達状態である。

**Mini Goal は状態、Issue は作業。**

この原則を SKILL.md に明記すること。

---

## 18.13 補足評価②：Goal Graph を事前に完成させようとしない

Goal の達成に必要な前提条件は、最初からすべて分かっているとは限らない。

調査や実装中に、新しい問題や制約が判明することがある。

そのため、最初から網羅的な DAG を作成させない。

### 推奨方針

- 最初は Root Goal と少数の Mini Goal だけでよい。
- 早い段階で実際の動作確認を行う。
- 不足している状態が判明したら Mini Goal を追加する。
- 不要な前提は依存関係から外す。
- 達成済みの検証も必要に応じて再評価する。

これにより、Cairn に近い探索型の開発フローを維持する。

**Goal Graph は完成済みの計画書ではなく、探索によって更新される仮説構造である。**

---

## 18.14 補足評価③：Skill の継続実行を無制限にしない

「Goal 達成まで繰り返す」という原則は重要だが、無制限の自動実行を意味してはならない。

Claude Code が同じ失敗を繰り返したり、外部依存の解消を待ち続けたりする可能性がある。

### 推奨対応

- 同じ失敗を無制限に再試行しない。
- 反復して進捗がない場合は別の仮説を検討する。
- 解決できない Blocker は Timeline に残す。
- 大きな仕様変更や破壊的変更は、必要に応じて人間の判断を求める。
- 明確な進捗・成功条件・終了条件を持たせる。
- トークンや実行時間の制約を尊重する。

Goal が未達成であっても、実行を安全に中断して次の Session へ引き継げる設計にする。

**永続的な継続性は DB が提供し、1つの Claude Code Session が無期限に動作することは要求しない。**

---

## 18.15 補足評価④：小ささを成果指標に含める

Beads のような機能の肥大化を避けることは、単なる実装上の好みではなく、このプロジェクトの重要な非機能要件である。

そのため、追加機能の採用基準を明確にする。

### 新機能追加の判断基準

次の条件をすべて確認する。

1. その機能がないことで、実際の Goal 達成に支障が出ているか。
2. Claude Code / GitHub / PostgreSQL の既存機能で代替できないか。
3. Skill のルール変更だけで解決できないか。
4. CLI / Script の小さな変更で対応できないか。
5. 導入によって責務分離が壊れないか。

不要な抽象化や将来の仮定だけに基づく機能追加を避ける。

特に、独自 Dispatcher、複雑な Scheduler、汎用 Knowledge Graph、専用 AI Merge Service は導入しない方針を維持する。

---

## 18.16 実装前に反映すべき必須修正

第三者レビューとして、以下を実装前の必須修正事項とする。

1. `requires` / `blocked_by` の意味と `ready` の判定規則を固定する。
2. Goal の Verification Evidence と、失効・再検証の扱いを決定する。
3. `required` Issue の未完了が、Goal の達成を無条件に妨げないことを保証する。
4. Root Goal が未達成かつ ready 候補がない場合の再探索処理を定義する。
5. DAG 更新時の同時実行・循環防止テストを用意する。
6. Timeline で変更前状態を復元できる範囲と、復元できない場合のエラー契約を明確にする。
7. GitHub Host を含む Issue 識別子を採用する。
8. DB 接続と GitHub 認証の最小権限を確認する。

これらは新しい大規模機能を要求するものではない。

既存の4テーブル、CLI、Skill の範囲で解決することを優先する。

---

## 18.17 追加すべき回帰テスト

次のケースは、通常の CRUD テストとは別に確認すること。

| テスト | 期待結果 |
|---|---|
| Goal を実装済みの状態で登録 | 追加 Issue なしで検証可能 |
| Goal 達成後に未完了 Issue が残る | Goal の `verified` を許容 |
| `required` Issue が不要になる | 関連付けを変更し理由を記録 |
| Mini Goal の検証が無効になる | `open` に戻し Timeline に記録 |
| 必要な Mini Goal が失効する | 親 Goal の検証状態を再評価 |
| DAG を同時更新する | 循環を作らない |
| 2 Agent が同じ Goal を更新 | Lost Update を発生させない |
| Root Goal 未達成、ready が空 | 不足条件を再探索 |
| GitHub API が一時的に失敗 | DB の関連付けを破壊しない |
| 別 Worktree から同じ Goal にアクセス | 最新の Current View を取得 |
| Session を途中終了・再開 | Timeline と Goal Graph から継続可能 |
| Goal 達成に必要な Issue が存在しない | 不要なら作らず直接実装・検証可能 |

これらのテストは、追加機能ではなく、設計の根本原則が守られているかを確認するためのものである。

---

## 18.18 最終レビュー結論

**本設計は、実装の複雑さを抑えながら、Claude Code に永続的な Goal-Oriented Blackboard を提供する方針として妥当である。**

ただし、次の3つの原則を崩してはならない。

### A. Goal Graph を Issue Tracker にしない

Goal は検証可能な状態であり、Issue はそのための作業である。

細かいタスク管理は GitHub に委譲する。

### B. Goal Graph を Scheduler にしない

DB は情報と整合性を管理する。

誰がいつ何を実行するかは Claude Code に任せる。

### C. Goal Graph を完成済みの計画書にしない

探索結果によって Mini Goal や依存関係は変化する。

常に Root Goal の成功条件を基準に、必要な状態だけ保持する。

---

### レビュー後の最重要原則

**Goal を達成するために、必要な状態だけを Graph に保持し、必要な Issue だけを実行する。**

**動くソフトウェアの完成が唯一の最終成果であり、Goal Graph 自体の高度化を目的にしてはならない。**

実装担当者は、第18章の必須修正事項を確認したうえで MVP に着手し、実開発で問題が確認されるまで機能追加を抑制すること。
