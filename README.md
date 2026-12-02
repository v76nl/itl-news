# iTL-News-Curator

![Python](https://img.shields.io/badge/Python-3.13%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![TypeScript](https://img.shields.io/badge/TypeScript-6.0-3178C6?style=flat-square&logo=typescript&logoColor=white)
![Vite](https://img.shields.io/badge/Vite-8.1-646CFF?style=flat-square&logo=vite&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-news__data.db-003B57?style=flat-square&logo=sqlite&logoColor=white)
![uv](https://img.shields.io/badge/uv-package%20manager-DE5FE9?style=flat-square)
![pnpm](https://img.shields.io/badge/pnpm-package%20manager-F69220?style=flat-square&logo=pnpm&logoColor=white)

IT・情報技術に関するニュースをRSSから自動収集し、正規表現とLLMで精査してデジタルサイネージ向け画面に表示するキュレーションシステム

## 目次

1. [概要](#1-概要)
2. [仕組み・技術スタック](#2-仕組み技術スタック)
3. [ディレクトリ構成](#3-ディレクトリ構成)
4. [システム仕様](#4-システム仕様)
5. [セットアップ・実行方法](#5-セットアップ実行方法)
6. [コマンドリファレンス](#6-コマンドリファレンス)
7. [課題・今後の予定](#7-課題今後の予定)

---

## 1. 概要

本プロジェクトは、iTLゼミの研究 (2026年秋学期) として開発しています

大手メディアやIT専門メディアが配信するRSSフィードから新着記事を自動収集し、中央大学国際情報学部 (iTL: Information Technology & Law) の学びである情報の仕組み・情報の法・グローバル教養に関わるニュースのみを抽出して施設モニター向けのサイネージ画面にスライドショー形式で表示するシステムです

1次フィルター(正規表現によるキーワードマッチング)で明らかな対象外記事を除外した上で、2次フィルター(LLMによる文脈判定)を実行することで、APIコストとレートリミット負荷を抑えながら高精度なキュレーションを実現します

---

## 2. 仕組み・技術スタック

### 2-1. アーキテクチャ概要

バックエンドで収集・判定・DB保存・JSON書き出しを行い、フロントエンドが生成された `news.json` を読み込んでデジタルサイネージとして描画する構成です

```mermaid
flowchart TD
    A["RSSフィードから新着記事を取得 (16メディア)"] --> A2["公開から7日より古い記事を除外"]
    A2 --> B["SQLiteの既存URLと照合・重複排除"]
    B --> C{"未処理の記事か"}
    C -- "No" --> D["処理をスキップ"]
    C -- "Yes" --> E["1次フィルター: NFKC正規化 + 正規表現マッチング"]
    E --> F{"キーワードを含むか"}
    F -- "No (1次除外)" --> G["word_filter_passed=0 / ai_filter_passed=NULL / is_related=0 でDB保存"]
    F -- "Yes (1次通過)" --> H["2次フィルター: LLM判定 (Gemini API / OpenRouter)"]
    H --> I{"情報技術関連か"}
    I -- "No (2次除外)" --> J["word_filter_passed=1 / ai_filter_passed=0 / is_related=0 でDB保存"]
    I -- "Yes (2次通過)" --> K["word_filter_passed=1 / ai_filter_passed=1 / is_related=1 でDB保存"]
    K --> L["backend/news.json と frontend/public/news.json を出力"]
    L --> M["Vite + TypeScript サイネージ画面でスライド表示"]
```

### 2-2. 技術スタック

| 領域                | 技術・ツール                           | 用途                                               |
| :------------------ | :------------------------------------- | :------------------------------------------------- |
| バックエンド言語    | Python 3.13+                           | ニュース収集・フィルタリング・DB管理               |
| パッケージ管理 (BE) | uv                                     | 仮想環境と依存パッケージの管理                     |
| HTTP / XML解析      | httpx, BeautifulSoup4, lxml            | RSSフィード取得およびXMLパース                     |
| LLM連携 / スキーマ  | openai (AsyncOpenAI), Pydantic         | Gemini API / OpenRouter呼び出しとJSON検証          |
| データベース        | SQLite (`news_data.db`)                | 収集済み記事・判定結果の永続化と重複排除           |
| フロントエンド      | TypeScript 6.0, Vite 8, qrcode, budoux | サイネージ画面の構築・QRコード生成・日本語文節改行 |
| パッケージ管理 (FE) | pnpm                                   | フロントエンド依存パッケージの管理                 |

---

## 3. ディレクトリ構成

バックエンドとフロントエンドを単一リポジトリで管理しています

```text
itl-news-curator/
├── .gitignore
├── .prettierrc
├── README.md
├── run.py                            # バックエンドとフロントエンドを同時起動するルートランチャー
│
├── docs/
│   ├── annotation-guideline.md       # 人手判定の判定者向け手引き (「iTLらしいか」だけを問う)
│   ├── itl-criteria.md               # iTLとの関連を明文化した判定基準 (LLMへの指示の元)
│   └── images/                       # README・PR用のスクリーンショット
│
├── tools/
│   └── annotation/
│       └── setup_sheets.gs           # 人手判定用スプレッドシートの準備・回収を行うApps Script
│
├── backend/                          # バックエンド (Python / uv)
│   ├── .python-version
│   ├── pyproject.toml
│   ├── uv.lock
│   ├── run_fresh.bat                 # reset_run.py をダブルクリックで実行するためのバッチ
│   ├── tests/                        # pytest のテストと、出力を比べる正解ファイル (golden/)
│   └── src/                          # バックエンドのソースコード
│       ├── main.py
│       ├── config.py                 # パス・User-Agent・保持日数・LLM判定件数の上限などの共有設定
│       ├── console.py                # Windowsのコンソールで日本語を出力するための設定
│       ├── fileio.py                 # 一時ファイル経由の安全な書き出し・CSV書き出し
│       ├── rss.py                    # 14種のRSSフィード取得・XMLパース処理
│       ├── filter.py                 # 1次(正規表現)・2次(LLM)フィルター処理
│       ├── url_resolver.py           # Google系URLから元記事URLへの展開処理
│       ├── database.py               # SQLiteの初期化・保存・news.json出力処理
│       ├── check_db.py               # DB登録件数・フィルター通過数の統計表示スクリプト
│       ├── dump_rss.py               # RSS取得時点の記事一覧をファイルに書き出すスクリプト
│       ├── export_annotation.py      # 人手判定用の記事一覧CSVと照合用CSVを書き出すスクリプト
│       ├── itl_criteria.py           # LLMに渡すiTLとの関連の判定基準 (docs/itl-criteria.md の要約)
│       ├── judge_ollama.py           # 照合用CSVの記事をOllamaのローカルLLMで判定するスクリプト (比較用)
│       ├── judge_gemini.py           # 照合用CSVの記事を2次フィルターと同じGeminiで判定するスクリプト (比較用)
│       ├── evaluate.py               # 人手判定を正解として、判定者間の一致度と各判定方式の精度を出すスクリプト
│       └── reset_run.py              # 既存DB・JSONを削除してクリーン再実行するスクリプト
│
└── frontend/                         # フロントエンド (Vite / TypeScript / pnpm)
    ├── index.html
    ├── package.json
    ├── pnpm-lock.yaml
    ├── tsconfig.json
    ├── public/                       # バックエンドが書き出すnews.jsonの配置ディレクトリ
    └── src/                          # フロントエンドのソースコード
        ├── main.ts                   # NewsMonitorクラスによるスライドショー・記事の取得と切り替え
        ├── title-layout.ts           # 見出しの文節分割・禁則・1文字ずつの表示・字詰め
        ├── qr.ts                     # 記事URLのQRコード生成とキャッシュ
        ├── format.ts                 # 媒体名の分離・日時の表示形式
        └── style.css
```

---

## 4. システム仕様

### 4-1. データベース仕様 (`news_data.db`)

重複排除とフィルター経過の追跡のため、SQLiteの `articles` テーブルに全処理結果を記録します

| カラム名             | データ型 | 制約                      | 説明                                                         |
| :------------------- | :------- | :------------------------ | :----------------------------------------------------------- |
| `url`                | TEXT     | PRIMARY KEY               | 記事のRSS元URL (重複防止の主キー)                            |
| `resolved_url`       | TEXT     |                           | Google系URLを展開した元記事URL (未展開時は NULL)             |
| `title`              | TEXT     | NOT NULL                  | 記事のタイトル                                               |
| `pub_date`           | TEXT     |                           | 記事の公開日時                                               |
| `description`        | TEXT     |                           | RSSの要約の先頭300文字 (要約がないフィードは NULL)           |
| `is_related`         | INTEGER  | NOT NULL                  | 情報技術関連の最終判定フラグ (1: True, 0: False)             |
| `reason`             | TEXT     |                           | LLMによる判定理由または除外・エラー理由                      |
| `word_filter_passed` | INTEGER  |                           | 1次フィルター通過フラグ (1: Passed, 0: Failed)               |
| `ai_filter_passed`   | INTEGER  |                           | 2次フィルター通過フラグ (1: Passed, 0: Failed, NULL: 未実施) |
| `created_at`         | TEXT     | DEFAULT CURRENT_TIMESTAMP | データベースへの挿入日時                                     |

### 4-2. 収集・フィルタリング仕様

1. **RSS収集 (`backend/src/rss.py`)**
    - Googleニュース検索、PR TIMES (新着)、Yahoo!ニュース、Livedoor (IT)、ITmedia、ASCII.jp、GIGAZINE、ZDNET Japan、Web担当者Forum、窓の杜、NHKニュースの計14フィードから記事を取得
    - 公開日時 (`pubDate`、RSS 1.0 では `dc:date`) が7日 (`MAX_ARTICLE_AGE_DAYS`) より古い記事は、更新の止まったフィードや過去記事の再配信を避けるため処理対象から外す。公開日時が読めない記事は判断できないため残す
    - RSSの `description` を要約として保存する。HTML・PR TIMES の画像や表の参照を除き、Web担当者Forum は本文全体を配信しているため本文の部分だけを使い、先頭300文字 (`MAX_DESCRIPTION_CHARS`) に切る。Googleニュースはタイトルと媒体名のリンクだけ、Yahoo!ニュースは配信がないため保存しない。今は保存するだけで、フィルターには使っていない
2. **1次フィルター (`backend/src/filter.py`)**
    - 記事タイトルをUnicode NFKC正規化した上で、IT・AI・セキュリティ関連キーワードの正規表現 (`KEYWORDS_PATTERN`) に一致する記事のみを通過させる
    - 英字キーワード (Google、OpenAI、AI、ITなど) は、前後に英字が続く場合は一致させない。「THE MANZAI」の `AI` のように、別の英単語の一部に一致するのを防ぐため。`AI` と `IT` は大文字だけに一致させる
3. **2次フィルター (`backend/src/filter.py`)**
    - 1次フィルター通過記事のうち、1回の実行につき先頭100件 (`LLM_MAX_ARTICLES_PER_RUN` で変更可) までをLLMで文脈判定する (残りは次回実行時に処理)
    - デフォルトで最大20件 (`LLM_BATCH_SIZE`) ずつまとめてバッチ判定を行い、Pydantic (`BatchNewsAnalysis`) で `id`・`is_related`・`reason` の配列JSON出力を検証する
    - 日次クォータ超過や通信失敗で判定できなかった記事はDBに保存せず、次回実行時に再判定する
4. **URL展開 (`backend/src/url_resolver.py`)**
    - 2次フィルターを通過した記事のうち、`news.google.com/rss/articles/...` や `google.com/url?q=...` 形式のURLを元記事URLへ展開して `resolved_url` に保存する
    - 外部サイトへの任意リダイレクトやプライベートIPへのアクセスを禁止し、2次通過分のみ低負荷で解決する
5. **JSON出力 (`backend/src/database.py`)**
    - `is_related = 1` の記事を `created_at DESC` 順で抽出し、`COALESCE(resolved_url, url)` を `url` として `backend/news.json` および `frontend/public/news.json` に書き出す

### 4-3. 外部API連携仕様

環境変数の設定状態に応じて、OpenAI互換クライアント (`AsyncOpenAI`) の接続先を自動切り替えします

| 項目             | Gemini API (優先)                                                                                     | OpenRouter API (フォールバック)                                         |
| :--------------- | :---------------------------------------------------------------------------------------------------- | :---------------------------------------------------------------------- |
| 判定条件         | `GEMINI_API_KEY` が設定されている場合                                                                 | `GEMINI_API_KEY` が未設定かつ `OPENROUTER_API_KEY` が設定されている場合 |
| エンドポイント   | `https://generativelanguage.googleapis.com/v1beta/openai/`                                            | `https://openrouter.ai/api/v1`                                          |
| デフォルトモデル | `gemini-2.5-flash-lite` (`GEMINI_MODEL` で変更可)                                                     | `openrouter/free`                                                       |
| バッチサイズ     | 1リクエストあたり最大20件 (`LLM_BATCH_SIZE` で変更可)                                                 | 1リクエストあたり最大20件 (`LLM_BATCH_SIZE` で変更可)                   |
| 並列数 / 待機    | 無料枠: 並列数1・4.5秒待機 (`2.5-flash` は12.5秒) / 有料枠 (`GEMINI_PAID=true`): 並列数5・0.1秒待機   | 並列数3・0.5秒待機                                                      |
| リトライ         | 一時的エラー (429 / 500 / 503 / 504) 時に指数バックオフで最大5回 (有料枠は3回 / 日次制限時は即時中断) | 一時的エラー時に指数バックオフで最大3回 (日次制限時は即時中断)          |

### 4-4. フロントエンド表示・操作仕様

- `frontend/public/news.json` (`/news.json`) を5秒間隔でポーリングし、未生成時の待機表示およびバックエンドによる更新時の自動再描画に対応
- 記事取得後は10秒間隔で自動スライドショー再生
- 白・黒・アクセント赤 (`#e83421`) の3色によるライトテーマで、幾何学図形の上にすりガラスのパネルを重ねたレイアウト
- 画面サイズに応じてルートのフォントサイズを変え、1920×1080 を基準に全要素を比例拡縮する
- 記事タイトル末尾の「 - 媒体名」を分離し、見出しとは別に媒体名と配信時刻 (当日は時刻のみ) を表示する
- 見出しは `budoux` による日本語文節単位のグルーピングと `text-wrap: balance` で自然な位置に改行し、文字数に応じて3段階に縮小する
- パネル上部に現在の記事番号・総数と時計を表示
- パネル右下に記事URLの透過SVG QRコード (`qrcode` パッケージでローカル生成・隣接スライド先読み) を表示し、スマートフォンからの閲覧に対応
- 下部のシークバーは記事ごとのセグメントで構成し、表示中セグメントの塗りで残り時間を示す
- `ArrowRight` / `ArrowLeft` キーで前後スライド移動、`Space` キーまたは画面ホバーで一時停止・再開、シークバーのセグメントクリックで任意スライドへジャンプ可能

### 4-5. 人手判定用データの書き出し (`backend/src/export_annotation.py`)

フィルターの精度を評価する正解データを作るため、RSSを取得した時点の記事一覧を研究メンバーに目視で判定してもらう

- 取得した全記事から、公開から7日より古い記事とURLの重複を除き、シード固定でシャッフルしてIDを振る
- 判定者用CSV (`annotation_<日時>.csv`) と照合用CSV (`_key.csv`) を分けて出力する
    - 判定者用: `ID`・`媒体`・`タイトル`・`URL`・`公開日時`・`関係ある`・`関係ない`・`微妙`・`備考`
    - 照合用: 元URL・展開後URL・1次フィルター通過・DB上のLLM判定と理由
    - 判定者がシステムの判定に引っ張られないよう、判定者用CSVにはシステムの判定を含めない
- `関係ある`・`関係ない`・`微妙` はチェックボックス用の列で、1行に1つだけ付ける。どれにも付いていない行は未判定として区別できる
- Googleニュース経由の記事は、判定者がリンク先を開きやすいよう元記事URLへ展開して出力する
- 取得日時・件数・シードは `_meta.json` に残し、同じ並び順を再現できるようにする

Google スプレッドシートでの準備と回収 (`tools/annotation/setup_sheets.gs`)

判定者1人につき1つのファイルを作り、2人とも全件を判定する。2人の判定が分かれた記事は、3人目が最終判断する。判定者には細かい基準を与えず「iTLらしいか」だけを問う ([判定の手引き](docs/annotation-guideline.md))。学生の感覚を正解データとし、明文化した基準 ([iTLとの関連の判定基準](docs/itl-criteria.md)) で動くLLMなどと比べるため

1. 新しいスプレッドシート (親ファイル) を作り、「ファイル → インポート」で判定者用CSVを読み込んで、タブ名を `判定` にする
2. 「拡張機能 → Apps Script」に `setup_sheets.gs` を貼り付け、`CONFIG` に判定者の名前を書く。メールアドレスは空でよく、その場合は「リンクを知っている全員が編集可」で共有する (メールアドレスを書く場合も、リポジトリには入れない)
3. 親ファイルを開き直すと出る「人手判定」メニューから、次の順に実行する
    1. 判定タブを整える: チェックボックス、二重チェックと判定済みの行の色、進み具合、URLのリンク化、判定基準タブ、集計用のタブを作る
    2. 判定者用ファイルを作って共有する: 判定タブと判定基準タブだけを写したファイルを判定者ごとに作り、チェックボックスと備考の列以外を保護して共有する。リンクで共有したファイルは、そのリンクを本人にだけ送る
    3. 試行を始める: 先頭の30件だけを表示する
    4. 本番を始める: 全件を表示する
    5. 判定を回収する: 各判定者の判定を親ファイルの `A`・`B` タブに値として写す
    6. 共有を止める: 回収を終えたら、判定者用ファイルのリンク共有と編集権限を外す
4. 親ファイルの `比較` タブで状態が「不一致」の行に最終判断を付ける。`一致度` タブに一致率と Cohen の κ が出る
5. `比較` タブを「ファイル → ダウンロード → カンマ区切り形式 (.csv)」で保存し、`evaluate.py` で各判定方式と比べる (6-2)
6. 照合用CSV (`_key.csv`) は親ファイルにだけ取り込み、判定者には渡さない

---

## 5. セットアップ・実行方法

### 5-1. 環境変数の設定

`backend/.env` ファイルを作成し、使用するAPIキーを設定します

```env
# Gemini API を使用する場合 (推奨・優先)
GEMINI_API_KEY=your_gemini_api_key
# 任意: 使用モデルを変更する場合 (デフォルト: gemini-2.5-flash-lite)
# GEMINI_MODEL=gemini-2.5-flash-lite
# 任意: 有料プランで並列実行・待機短縮を有効にする場合
# GEMINI_PAID=false
# 任意: 1リクエストあたりのバッチ判定件数を変更する場合 (デフォルト: 20)
# LLM_BATCH_SIZE=20
# 任意: 収集対象とする記事の公開からの日数を変更する場合 (デフォルト: 7)
# MAX_ARTICLE_AGE_DAYS=7
# 任意: 1回の実行でLLMに判定させる記事数の上限を変更する場合 (デフォルト: 100)
# LLM_MAX_ARTICLES_PER_RUN=100

# OpenRouter API をフォールバックとして使用する場合
# OPENROUTER_API_KEY=your_openrouter_api_key
```

### 5-2. ルートからの同時起動 (推奨)

事前に各ディレクトリの依存パッケージをインストールしておきます

```bash
cd backend && uv sync
cd ../frontend && pnpm install
```

リポジトリのルートからランチャーを実行すると、バックエンドとフロントエンドを並列で同時に起動できます (`Ctrl+C` で両方を停止)

```bash
uv run run.py
```

### 5-3. 個別に実行する場合

#### 5-3-1. バックエンドの実行 (ニュース収集・JSON生成)

```bash
cd backend
uv sync
uv run src/main.py
```

`frontend/public/news.json` が生成された後、フロントエンドを起動します

#### 5-3-2. フロントエンドの起動 (サイネージ表示)

```bash
cd frontend
pnpm install
pnpm dev
```

起動後にコンソールへ表示されるローカルURL (例: `http://localhost:5173/`) にブラウザでアクセスします

---

## 6. コマンドリファレンス

### 6-1. ルート (リポジトリ直下)

| コマンド                | 説明                                                                  |
| :---------------------- | :-------------------------------------------------------------------- |
| `uv run run.py`         | バックエンド (`src/main.py`) とフロントエンド (`pnpm dev`) を並列起動 |
| `uv run run.py --reset` | DB・JSONを初期化する `src/reset_run.py` とフロントエンドを並列起動    |
| `uv run run.py --host`  | フロントエンドの Vite サーバーに `--host` を渡して並列起動            |

### 6-2. バックエンド (`backend/` ディレクトリ)

| コマンド                                               | 説明                                                                                                                                                                                                                                                                        |
| :----------------------------------------------------- | :-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `uv sync`                                              | `pyproject.toml` と `uv.lock` に基づき仮想環境へ依存パッケージをインストール                                                                                                                                                                                                |
| `uv run src/main.py`                                   | 未処理記事の収集・1次/2次フィルター判定・DB保存・`news.json` 更新を実行                                                                                                                                                                                                     |
| `uv run src/check_db.py`                               | DBの合計件数および1次/2次フィルター通過件数の統計を表示                                                                                                                                                                                                                     |
| `uv run src/dump_rss.py`                               | RSSを取得した時点の記事一覧を `rss_snapshot.jsonl` に上書き出力 (DB・LLMには触れない)                                                                                                                                                                                       |
| `uv run src/dump_rss.py --format csv`                  | 同じ一覧をBOM付きCSV (`rss_snapshot.csv`) で出力。`-o` で出力先を指定できる                                                                                                                                                                                                 |
| `uv run src/export_annotation.py`                      | 人手判定用の `annotation_<日時>.csv` と、システム判定を記録した `_key.csv`・`_meta.json` を出力                                                                                                                                                                             |
| `uv run src/judge_ollama.py <_key.csv> --model <名前>` | 照合用CSVの全記事をOllamaのモデルで判定し、`<接頭辞>_ollama_<モデル>.csv` に「関係ある」の確率を出力。`--model` は複数指定でき、`--base-url` で接続先を変えられる                                                                                                           |
| `uv run src/judge_gemini.py <_key.csv>`                | 照合用CSVの全記事を2次フィルターと同じ仕組みで判定し、`<接頭辞>_gemini_<モデル>_<指示文>.csv` に出力。指示文は本番の `current` と判定基準に基づく `itl` (`--prompt` で選ぶ。デフォルトは両方)。出力があれば、判定に失敗した記事だけを判定し直す                             |
| `uv run src/evaluate.py <比較タブ.csv> <_key.csv>`     | 判定者間の一致率・κと、人手判定を正解とした各方式 (正規表現・DB上のGemini・`_ollama_*.csv`・`_gemini_*.csv`) の正解率・適合率・再現率・F1・AUCを表示。`--pred 名前=パス` で判定を追加、`--maybe-as` で微妙の扱い、`--errors N` で外した記事、`-o` で記事ごとの比較CSVを出力 |
| `uv run src/reset_run.py`                              | 既存の `news_data.db` と `news.json` を削除し、最初からクリーン再実行                                                                                                                                                                                                       |
| `run_fresh.bat`                                        | Windows環境で `src/reset_run.py` をダブルクリックで実行するバッチ                                                                                                                                                                                                           |
| `uv run pytest`                                        | テストを実行する。出力の正解ファイルを作り直すときは `UPDATE_GOLDEN=1` を付ける                                                                                                                                                                                             |

### 6-3. フロントエンド (`frontend/` ディレクトリ)

| コマンド       | 説明                                                                |
| :------------- | :------------------------------------------------------------------ |
| `pnpm install` | フロントエンドの依存パッケージをインストール                        |
| `pnpm dev`     | Viteの開発用ローカルサーバーを起動                                  |
| `pnpm build`   | TypeScriptの型チェックと本番向け静的ファイルビルド (`dist/` へ出力) |
| `pnpm preview` | ビルド済み `dist/` のローカルプレビューサーバーを起動               |

---

## 7. 課題・今後の予定

開発中のメモとして、現在の課題と検討事項を記録しています

### 7-1. 課題 (Problems)

- OpenRouterの無料API (`openrouter/free`) ではモデルによってJSON / Pydantic形式での安定した応答が得られない場合がある
- 正規表現による1次フィルターの精度調整 (誤検知や取りこぼしの改善)
- 現状のRSSフィードセットでは、iTLの学びに密接に関わるニュースの割合が少ない
- 1次フィルターのキーワードと2次フィルターのLLMへの指示がIT・AI・セキュリティ寄りで、iTLの学びのうち法・政策・国際関係・メディアの記事 (著作権、ダークパターン、輸出規制など) を取りこぼしている。[iTLとの関連の判定基準](docs/itl-criteria.md) に合わせて見直す

### 7-2. TODO

- 人手判定による正解データの作成
    - 判定基準の文書 (関係ある・関係ない・微妙の定義と例) を作り、少数の記事で試行してから本番を行う
    - 全員が判定する共通部分 (一致度の算出用) と、手分けする部分に分ける
    - LLMはタイトルのみで判定しているため、判定者もタイトルで判断し、迷ったときだけリンクを開く
- 第1回の851件を Gemini でも判定する (DBにある Gemini の判定は4件だけのため、`evaluate.py` で比べられない)
- LLMへの入力にタイトルに加えて要約を渡す
    - RSSの `description` を優先する (ITmedia・ASCII.jp・GIGAZINE・ZDNET Japan・窓の杜・PR TIMES・Livedoor・NHKは配信あり。Web担当者Forumは本文全体のため先頭を切り出す)
    - `description` のないYahoo!ニュース・Googleニュースは、記事ページの `og:description` で補う
    - 入力トークンが3〜4倍になるため、無料枠での1日の判定件数は減る
- 高精度な有料API (Gemini有料枠など) における応答速度・判定精度の検証
- 2次フィルターの判定方式の比較 (7-4)
- フッター左側の記事詳細エリア (AI要約・関連タグ・文脈解説) の実装
- Docker化およびGitHub Actionsによる1日1回の定期実行・SNS自動投稿連携

### 7-3. 検証済み無料APIメモ

- `openai/gpt-oss-120b:free` : 精度・安定性やや低
- `google/gemma-4-31b-it:free` : エラー発生
- `deepseek/deepseek-v4-flash:free` : 検証対象
- `nvidia/nemotron-3-super-120b-a12b:free` : エラー発生

### 7-4. 判定方式の比較案

人手判定を正解として、次の方式を同じ記事で比べる。判定部分を差し替えられる作りにし、正解率・確率の当てになりやすさ・1件あたりの時間と費用を比べる

| 方式                          | 種類                              | 備考                                                                                                              |
| ----------------------------- | --------------------------------- | ----------------------------------------------------------------------------------------------------------------- |
| 正規表現                      | ルール                            | 現在の1次フィルター                                                                                               |
| Gemini                        | 汎用LLM (文章生成)                | 現在の2次フィルター                                                                                               |
| Jev (TypeSafe AI)             | 意思決定モデル (API)              | 選択肢と確率を返す。料金は安いがウェイトリスト制で、日本語の精度と内部構造は未公開                                |
| ローカルLLM (LLM-as-Jev 方式) | 汎用LLMを意思決定モデルとして使う | `Y` / `N` の出力確率を読む (`judge_ollama.py`)。VRAM 16GBのGPUで Gemma 4 26B-A4B が動き、851件を約5分で判定できた |
| 日本語BERT系の分類モデル      | 学習済み分類器                    | 人手判定のデータで学習する。ラベル付き記事が数百〜千件必要                                                        |

- 確率を返す方式では、確率が中間の記事を「微妙」とみなすなど、しきい値で区分を定義し直せる
- ローカルのLLMは Ollama / vLLM の OpenAI 互換APIで動かせるため、接続先URLとモデル名の差し替えで移行できる

#### 予備比較 (人手判定の前)

第1回の851件に、仮の正解としてClaudeが付けたラベルで比べた。関係ある341件・関係ない373件で比べ、微妙137件は除いた。指示文とClaudeのラベルはどちらも [判定基準](docs/itl-criteria.md) に基づくため、実際より高く出ている可能性がある。人手判定がそろったら比べ直す

| 方式            | 正解率 | 適合率 | 再現率 | F1    | AUC   | 851件の判定時間       |
| --------------- | ------ | ------ | ------ | ----- | ----- | --------------------- |
| 正規表現 (1次)  | 0.863  | 0.962  | 0.742  | 0.838 | 0.858 | -                     |
| Qwen3 8B        | 0.923  | 0.933  | 0.903  | 0.918 | 0.978 | (遅い原因が未確認)    |
| Gemma 3 12B     | 0.887  | 0.822  | 0.974  | 0.891 | 0.973 | (CPU実行のため参考外) |
| Qwen3 14B       | 0.952  | 0.930  | 0.974  | 0.951 | 0.991 | 約1分                 |
| Qwen3.5 9B      | 0.933  | 0.893  | 0.977  | 0.933 | 0.985 | 約2分                 |
| Gemma 4 12B     | 0.950  | 0.905  | 1.000  | 0.950 | 0.998 | 約4分                 |
| Gemma 4 26B-A4B | 0.978  | 0.960  | 0.994  | 0.977 | 0.998 | 約5分                 |

- ローカルLLMはどれも、正規表現が取りこぼしていた法・政策・国際関係の記事を拾えた
- Gemma 4 26B-A4B が最もよく、外したのは16件。多くは国際経済・宇宙ビジネスなど「グローバル教養」に広く取れば関係あると言えるもの
- 確率はほぼ0か1に分かれ、確率が中間 (0.2〜0.8) の記事は全体の1〜3%だった。Qwen3.5 9B だけは35%が中間で、微妙な記事を見分けるのに使える可能性がある
