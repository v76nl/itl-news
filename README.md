# iTL-News-Curator

## Problems

- OpenRouterの無料APIだとJSONやPydantic形式での回答が得られない？
- 正規表現のフィルタリングが、やりたい動作をしていない
- 現状のrssフィードセットだと、そもそもiTL関連ニュースが少ない

### TODO

- 有料の、jsonでちゃんと解答を得られる高性能なAIのAPIを試してみる
    - Geminiとか
    - 応答時間も重要
    - 勉強のためにも
- jsonではなく「yesかnoで答えて」で判定させることは可能か？
- ニュースサイト、RSSフィードのレパートリー増やす

## API

- openai/gpt-oss-120b:free = やや低
- google/gemma-4-31b-it:free = エラー
- deepseek/deepseek-v4-flash:free
- nvidia/nemotron-3-super-120b-a12b:free = エラー

## システム概要のまとめ

- **データ収集と一次フィルター**
    - ニュースサイトが配信する公式のRSSフィードから記事を取得する。
    - 正規表現を用いたキーワードマッチングにより、無関係な記事を遮断する。
    - これにより、LLMへの送信数を減らしAPIコストを削減する。

- **LLMによる二次フィルター**
    - OpenRouter経由で `openai/gpt-4o-mini` を呼び出す。
    - Pydanticを用いたStructured Outputs機能により、判定結果を確実なJSON形式で取得する。
    - 非同期処理（`asyncio`）を実装し、複数の記事を並列で高速に判定する。

- **データの蓄積**
    - 判定を通過した記事データをSQLiteデータベースに保存する。
    - URLをユニークキーに指定し、重複した記事の登録を防止する。

- **メディアへの配信と掲出**
    - 定期実行時に、判定を通過したニュースをSNSへ自動で投稿する。
    - 施設モニターへの掲出用として、Viteを使用したWebフロントエンド画面を開発する。

- **定期実行環境**
    - バックエンドの実行環境はDockerおよび `uv` でコンテナ化する。
    - GitHub Actionsのスケジュールトリガーなどを用いて1日1回自動実行する。

---

## ディレクトリ構成

バックエンドとフロントエンドを1つのリポジトリで管理するモノリポ構成を推奨する。
フロントエンドのパッケージ管理には `pnpm` を使用する。

```text
news-filter-app/
├── .github/
│   └── workflows/
│       └── cron.yml          # GitHub Actionsの定期実行設定
├── backend/                  # バックエンド（Python環境）
│   ├── Dockerfile            # 定期実行用のDocker定義
│   ├── pyproject.toml        # uvで管理する依存関係ファイル
│   ├── uv.lock               # uvのロックファイル
│   └── src/
│       ├── __init__.py
│       ├── main.py           # 定期実行のエントリポイント
│       ├── rss.py            # RSSフィード取得ロジック
│       ├── filter.py         # 一次フィルターおよびOpenRouter連携
│       └── database.py       # SQLiteへのデータ保存・取得処理
└── frontend/                 # フロントエンド（Vite + pnpm環境）
    ├── index.html            # モニター表示用のメインHTML
    ├── package.json          # フロントエンドの依存関係ファイル
    ├── pnpm-lock.yaml        # pnpmのロックファイル
    ├── vite.config.js        # Viteの設定ファイル
    └── src/
        ├── main.js           # API等からデータを取得して画面を描画するロジック
        └── style.css

```

## 仕様書

### システム概要

本システムは、大手ニュースサイトのRSSフィードから自動で記事を収集する。
情報技術に関連する記事のみを抽出する。
抽出には正規表現による1次フィルターと、LLMによる2次フィルターを組み合わせる。
判定結果はデータベースに保存し、外部への掲出や配信に利用する。

### データ構造（データベース仕様）

データベースファイルは `news_data.db` とする。

#### articles テーブル

| カラム名 | データ型 | 制約 | 説明 |
| :--- | :--- | :--- | :--- |
| `url` | TEXT | PRIMARY KEY | 記事の固定URL（重複防止の主キー） |
| `title` | TEXT | NOT NULL | 記事のタイトル |
| `pub_date` | TEXT | | 記事の公開日時 |
| `is_related` | INTEGER | NOT NULL | 情報関連かどうかの最終判定フラグ（1: True, 0: False） |
| `reason` | TEXT | | LLMが判定した理由、またはエラー時のログ |
| `word_filter_passed` | INTEGER | | 1次ワードフィルター通過フラグ（1: Passed, 0: Failed） |
| `ai_filter_passed` | INTEGER | | 2次AIフィルター通過フラグ（1: Passed, 0: Failed, NULL: 未実施） |
| `created_at` | TEXT | DEFAULT CURRENT_TIMESTAMP | データベースへの挿入日時 |

---

### 処理・データ保存の流れ

本システムの定期実行におけるデータ処理・フィルタリングおよび保存のプロセスは以下の通りです。

```mermaid
graph TD
    A[RSSフィードから新着記事を取得] --> B[データベースの既存URLと照合 重複排除]
    B --> C{未処理の記事か？}
    C -- No --> D[処理をスキップ]
    C -- Yes --> E[1次フィルター 正規表現マッチング]
    E --> F{キーワードが含まれるか？}
    F -- No: 1次除外 --> G[word_filter_passed=0, ai_filter_passed=NULL, is_related=0, reason=除外理由 を設定してDB保存]
    F -- Yes: 1次通過 --> H[word_filter_passed=1 を設定]
    H --> I[2次フィルター OpenRouter LLM判定]
    I --> J{IT・情報技術関連か？}
    J -- No: 2次除外 --> K[word_filter_passed=1, ai_filter_passed=0, is_related=0, reason=判定理由 を設定してDB保存]
    J -- Yes: 2次通過 --> L[word_filter_passed=1, ai_filter_passed=1, is_related=1, reason=判定理由 を設定してDB保存]
    L --> M[フロントエンド表示用の news.json を出力]
```

1. **データ取得 & 重複判定**
   - 各RSSフィードから記事データを全件取得します。
   - `url` カラムをキーにデータベースを走査し、すでに登録されているURLは重複排除してスキップし、新規の未処理記事のみを抽出します。
2. **1次フィルター（キーワード判定）**
   - 抽出した記事タイトルに対し、IT関連の正規表現キーワードでパターンマッチングを行います。
   - 非該当記事は「除外」とし、`word_filter_passed = 0` / `ai_filter_passed = NULL` / `is_related = 0` として即座にデータベースに記録します。
3. **2次フィルター（LLMによる文脈精査）**
   - 1次フィルターを通過した記事について、OpenRouter経由でLLM（`openrouter/free`）に判定依頼を送ります。
   - IT関連と判定されたものは `ai_filter_passed = 1` / `is_related = 1` として、そうでないものは `ai_filter_passed = 0` / `is_related = 0` としてデータベースに保存します。
   - ※ APIの負荷軽減・エラー防止のため、並列アクセス数は3に制御され、かつレートリミット（429）発生時には自動リトライ・指数バックオフを行います。
4. **フロントエンド用出力**
   - `is_related = 1` となったニュースのみをデータベースから抽出し、フロントエンドが参照する `news.json` ファイルとして出力します。

---

### 外部API連携仕様（OpenRouter）

- **エンドポイント**: `https://openrouter.ai/api/v1`
- **利用モデル**: `openrouter/free` (自動的に利用可能な無料モデルにルーティングされます)
- **認証方法**: 環境変数 `OPENROUTER_API_KEY` からトークンを取得する。

---

## 開発の流れ

本システムの開発時には、データベーススキーマの変更確認やフィルター判定のデバッグを容易にするため、以下のフローで開発を行います。

1. **環境変数の準備**
   - `backend/` 直下に `.env` ファイルを作成し、`OPENROUTER_API_KEY` を設定します。
2. **コードの変更**
   - 必要に応じて、RSS取得元 (`rss.py`)、1次キーワード定義 (`filter.py`)、またはDB定義 (`database.py`) などを修正します。
3. **クリーン実行（DB初期化 ＋ 取得・判定）**
   - スキーマ変更時や、最初からデータをクリーンに再取得したい場合は、DBを削除してメイン処理を一発で走査するリセットツールを実行します。
     - Windowsの場合：`run_fresh.bat` を実行します。
     - ターミナルの場合：`uv run src/reset_run.py` を実行します。
4. **データの状態確認**
   - 実行終了後、DB確認用スクリプトを実行して、取得された件数やフィルター通過結果を確認します。
     ```bash
     uv run src/check_db.py
     ```
   - これにより、全件データ、ワードフィルター通過数、AIフィルター通過数を一目で把握し、判定精度（キーワードの過不足など）の調整を行うことができます。

---

## 各種コマンド

バックエンド（`backend/` ディレクトリ内）で利用する主要なコマンドの一覧です。

| コマンド / スクリプト | 実行ディレクトリ | 説明 |
| :--- | :--- | :--- |
| `uv run src/main.py` | `backend/` | ニュース収集・フィルター・DB保存のメインパイプラインを実行します。（重複していない新規の差分のみ処理） |
| `uv run src/check_db.py` | `backend/` | 保存されているデータベースの統計情報（全件、1次通過、2次通過数）と最新の記事一覧を標準出力します。 |
| `uv run src/reset_run.py` | `backend/` | 既存のDB (`news_data.db`) と `news.json` を削除し、最初からクリーンな状態でメインパイプラインを実行します。 |
| `run_fresh.bat` | `backend/` | Windows環境向けの一括リセット実行バッチファイルです（上記 `reset_run.py` と同等処理をダブルクリック等で起動可能）。 |
