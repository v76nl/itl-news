# iTL-News-Curator

本プロジェクトは、IT・情報技術に関するニュースをRSSから自動収集し、キーワードフィルター（1次）およびLLM（2次）で精査した上で、施設モニター向けのデジタルサイネージ画面にスライドショー形式で表示するシステムです。

## Problems

- OpenRouterの無料APIだとJSONやPydantic形式での回答が得られない？
- 正規表現のフィルタリングが、やりたい動作をしていない
- 現状のrssフィードセットだと、そもそもiTL関連ニュースが少ない

### TODO

- google検索のrssのurlのとき、そのリダイレクト後をhead取得するのは危険？
    - ban/blockされるリスクと処理速度低下が気になる
    - プライベートIPへのリダイレクトを禁止する
- 有料の、jsonでちゃんと解答を得られる高性能なAIのAPIを試してみる
    - Geminiとか
    - 応答時間も重要
    - 勉強のためにも
- jsonではなく「yesかnoで答えて」で判定させることは可能か？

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

バックエンドとフロントエンドを1つのリポジトリで管理する構成をとっています。
フロントエンドのパッケージ管理には `pnpm` を使用します。

```text
itl-news-curator/
├── backend/                  # バックエンド（Python環境 / uv）
│   ├── run_fresh.bat         # クリーン再実行用バッチファイル
│   ├── pyproject.toml        # uvで管理する依存関係ファイル
│   ├── uv.lock               # uvのロックファイル
│   └── src/
│       ├── main.py           # 定期実行のエントリポイント
│       ├── rss.py            # RSSフィード取得ロジック
│       ├── filter.py         # 1次/2次フィルターおよびOpenRouter連携
│       ├── database.py       # SQLiteへのデータ保存・取得処理
│       ├── check_db.py       # DB統計情報・データ確認用スクリプト
│       └── reset_run.py      # DB・JSONクリア実行スクリプト
└── frontend/                 # フロントエンド（Vite + pnpm + TypeScript）
    ├── index.html            # モニター表示用のメインHTML
    ├── package.json          # フロントエンドの依存関係ファイル
    ├── pnpm-lock.yaml        # pnpmのロックファイル
    ├── tsconfig.json         # TypeScriptの設定ファイル
    └── src/
        ├── main.ts           # データを取得して画面を描画・スライド制御するロジック
        └── style.css         # スライドショー等のCSS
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

| カラム名             | データ型 | 制約                      | 説明                                                            |
| :------------------- | :------- | :------------------------ | :-------------------------------------------------------------- |
| `url`                | TEXT     | PRIMARY KEY               | 記事の固定URL（重複防止の主キー）                               |
| `title`              | TEXT     | NOT NULL                  | 記事のタイトル                                                  |
| `pub_date`           | TEXT     |                           | 記事の公開日時                                                  |
| `is_related`         | INTEGER  | NOT NULL                  | 情報関連かどうかの最終判定フラグ（1: True, 0: False）           |
| `reason`             | TEXT     |                           | LLMが判定した理由、またはエラー時のログ                         |
| `word_filter_passed` | INTEGER  |                           | 1次ワードフィルター通過フラグ（1: Passed, 0: Failed）           |
| `ai_filter_passed`   | INTEGER  |                           | 2次AIフィルター通過フラグ（1: Passed, 0: Failed, NULL: 未実施） |
| `created_at`         | TEXT     | DEFAULT CURRENT_TIMESTAMP | データベースへの挿入日時                                        |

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

## 開発・実行の流れ

### 1. バックエンド（収集・判定）の実行

本システムは、新規追加された記事の差分のみを取得・判定する仕組みです。

1. **環境変数の準備**
    - `backend/` 直下に `.env` ファイルを作成し、`OPENROUTER_API_KEY` を設定します。
2. **実行**
    - 新規の未処理記事のみを処理する場合:
        ```bash
        cd backend
        uv run src/main.py
        ```
    - 既存DBや `news.json` をリセットしてクリーンに再取得する場合:
        ```bash
        cd backend
        uv run src/reset_run.py
        ```
        （Windows環境であれば `run_fresh.bat` をダブルクリック等で実行することも可能です）
3. **データ状態の確認**
    - データベースの全統計（合計・各フィルター通過数）を確認する場合:
        ```bash
        uv run src/check_db.py
        ```

### 2. フロントエンド（サイネージ表示）の実行

Vite + TypeScript + pnpm を使用したWebモニター画面です。

1. **依存関係パッケージのインストール**
    ```bash
    cd frontend
    pnpm install
    ```
2. **開発用ローカルサーバーの起動**
    ```bash
    pnpm run dev
    ```
    ブラウザで表示されたローカルURL（`http://localhost:5173/` または `http://localhost:5174/` など）にアクセスすると、デジタルサイネージ風のニューススライドショーモニターが表示されます。
3. **ビルド**
    ```bash
    pnpm run build
    ```
    本番向けに最適化した静的アセットファイル（HTML/CSS/JS）が `dist/` ディレクトリに生成されます。

---

## 主要コマンドリファレンス

### バックエンド（`backend/` ディレクトリ）

| コマンド                  | 説明                                                                                       |
| :------------------------ | :----------------------------------------------------------------------------------------- |
| `uv run src/main.py`      | 新着ニュースの収集・判定を行い、DBに保存＆フロント用 `news.json` を更新します。            |
| `uv run src/check_db.py`  | データベースの登録件数やフィルター通過数などの統計情報、および最新記事の一覧を表示します。 |
| `uv run src/reset_run.py` | 既存のDBと `news.json` を全削除し、最初からクリーンな状態で全取得・判定を実行します。      |
| `run_fresh.bat`           | 上記 `reset_run.py` をWindows環境でワンクリック実行するためのバッチファイルです。          |

### フロントエンド（`frontend/` ディレクトリ）

| コマンド       | 説明                                                                 |
| :------------- | :------------------------------------------------------------------- |
| `pnpm install` | フロントエンド開発に必要なパッケージをセットアップします。           |
| `pnpm dev`     | ホットリロード対応の開発用Webサーバーを起動します。                  |
| `pnpm build`   | 本番用ビルドを行い、`dist/` ディレクトリに静的ファイルを出力します。 |
