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
- ニュースサイト、RSSフィードのレパートリー増やす

## API

- openai/gpt-oss-120b:free = やや低
- google/gemma-4-31b-it:free = エラー
- deepseek/deepseek-v4-flash:free
- nvidia/nemotron-3-super-120b-a12b:free = エラー

## システム概要のまとめ

開発するシステムの全体像と各機能の要点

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

## システム仕様書

### 1. システム概要

本システムは、大手ニュースサイトのRSSフィードから自動で記事を収集する。
情報技術に関連する記事のみを抽出する。
抽出には正規表現による1次フィルターと、LLMによる2次フィルターを組み合わせる。
判定結果はデータベースに保存し、外部への掲出や配信に利用する。

---

### 2. 機能要件

- **データ収集機能**
- 指定されたニュースサイトのRSSフィードを定期的に取得する。
- 記事のタイトル、URL、公開日時を抽出する。

- **1次フィルター機能（キーワード判定）**
- 事前に定義した情報科学系のキーワード群に基づく正規表現を使用する。
- 記事タイトルがキーワードにマッチするか判定する。
- マッチしない明らかな無関係記事をこの段階で除外する。

- **2次フィルター機能（LLM文脈判定）**
- 1次フィルターを通過した記事を対象とする。
- OpenRouterを介して `openai/gpt-4o-mini` に記事内容を送信する。
- 記事が情報を扱う主題に真に関連しているかを文脈から判定する。
- Pydanticを用いたStructured Outputs機能により、結果を完全な構造化データとして受け取る。
- 処理速度向上のため、複数記事の判定を非同期並列処理（`asyncio`）で行う。

- **データ蓄積機能**
- 判定したすべての記事情報をSQLiteデータベースに保存する。
- 同じURLの記事を二度判定しないよう、重複排除を行う。

---

### 3. データ構造（データベース仕様）

データベースファイルは `news_data.db` とする。

#### articles テーブル

| カラム名 | データ型 | 制約 | 説明 |
| --- | --- | --- | --- |
| `url` | TEXT | PRIMARY KEY | 記事の固定URL（重複防止の主キー） |
| `title` | TEXT | NOT NULL | 記事のタイトル |
| `pub_date` | TEXT |  | 記事の公開日時 |
| `is_related` | INTEGER | NOT NULL | 情報関連かどうかの判定フラグ（1: True, 0: False） |
| `reason` | TEXT |  | LLMが判定した理由 |
| `created_at` | TEXT | DEFAULT CURRENT_TIMESTAMP | データベースへの挿入日時 |

---

### 4. 外部API連携仕様（OpenRouter）

- **エンドポイント**: `https://openrouter.ai/api/v1`
- **利用モデル**: `openai/gpt-4o-mini`
- **認証方法**: 環境変数 `OPENROUTER_API_KEY` からトークンを取得する。

---
