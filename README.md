# iTL News

![Python](https://img.shields.io/badge/Python-3.13%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![TypeScript](https://img.shields.io/badge/TypeScript-6.0-3178C6?style=flat-square&logo=typescript&logoColor=white)
![Vite](https://img.shields.io/badge/Vite-8.1-646CFF?style=flat-square&logo=vite&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-003B57?style=flat-square&logo=sqlite&logoColor=white)
![uv](https://img.shields.io/badge/uv-DE5FE9?style=flat-square&logo=uv&logoColor=white)
![pnpm](https://img.shields.io/badge/pnpm-F69220?style=flat-square&logo=pnpm&logoColor=white)

ニュースサイトの新着記事から、中央大学国際情報学部 (iTL) の学びに関係あるものをLLMで選び、スマホ・PC向けの一覧、学内のサイネージ、Discord で届けるシステム

![サイネージ画面](docs/images/signage-after.png)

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

大手メディアやIT専門メディアが配信するRSSフィードから新着記事を自動収集し、中央大学国際情報学部 (iTL: Information Technology & Law) の学びである情報の仕組み・情報の法・グローバル教養に関わるニュースのみを抽出して届けるシステムです。選んだニュースは、スマホ・PC向けの一覧ページ、施設モニター向けのサイネージ (スライドショー)、Discord への毎朝の投稿 (まとめの画像付き) で見られます

記事は2段階で選びます。1次フィルター (正規表現) でIT・セキュリティなどのキーワードを含む記事に絞り、2次フィルター (LLM) でタイトルがiTLの学びに関係あるかを判定します。LLMは部のPCのローカルLLM (Gemma 4) を優先し、届かないときはAPI (Gemini / OpenRouter) を使います

---

## 2. 仕組み・技術スタック

### 2-1. アーキテクチャ概要

収集と判定は、ローカルLLMのある部のPCで毎朝行います。できた `news.json` を GitHub に上げ、GitHub Actions が画面と一緒に GitHub Pages に置きます。Discord には部のPCから直接投稿します (運用の手順は 5-4)

```mermaid
flowchart LR
    subgraph PC["部のPC (cron で毎日4:00、日本時間)"]
        MAIN["収集・判定・見出しの整形・おすすめ度 (main.py)"]
        OLLAMA["Ollama (Gemma 4)"] --> MAIN
        MAIN <--> DB[("news_data.db")]
        DB --> NOTIFY["Discord への投稿とまとめの画像 (notify_discord.py)"]
    end

    subgraph GH["GitHub"]
        DATA["news-data ブランチ (news.json)"] --> ACTIONS["Actions (毎日5:00)"]
        CODE["main ブランチ (frontend/)"] --> ACTIONS
        ACTIONS --> PAGES["GitHub Pages"]
    end

    RSS["RSSフィード (20本)"] --> MAIN
    API["API: Gemini / OpenRouter"] -. "ローカルLLMに届かないとき" .-> MAIN
    MAIN -- "news.json を push" --> DATA
    PAGES --> LIST["一覧 (スマホ・PC)"]
    PAGES --> SIGNAGE["サイネージ (施設モニター)"]
    NOTIFY --> DISCORD["Discord サーバー"]
    DISCORD -. "一覧へのリンク" .-> LIST
```

1回の実行 (`backend/src/main.py`) の流れは次のとおりです (詳しくは 4-2)

```mermaid
flowchart TD
    A["RSSフィードから新着記事を取得 (20本)"] --> A2["公開から7日より古い記事を除外"]
    A2 --> B["SQLiteの既存URLと照合・重複排除"]
    B --> C{"未処理の記事か"}
    C -- "No" --> D["処理をスキップ"]
    C -- "Yes" --> E["1次フィルター: NFKC正規化 + 正規表現マッチング"]
    E --> F{"キーワードを含むか"}
    F -- "No (1次除外)" --> G["word_filter_passed=0 / ai_filter_passed=NULL / is_related=0 でDB保存"]
    F -- "Yes (1次通過)" --> H["2次フィルター: LLM判定 (ローカルLLM Gemma 4、届かなければ Gemini API / OpenRouter)"]
    H --> I{"iTLに関係あるか"}
    I -- "No (2次除外)" --> J["word_filter_passed=1 / ai_filter_passed=0 / is_related=0 でDB保存"]
    I -- "Yes (2次通過)" --> K["word_filter_passed=1 / ai_filter_passed=1 / is_related=1 でDB保存"]
    K --> K2["Googleニュースなどの URL を元記事の URL に展開"]
    K2 --> K3["見出しの整形: プログラムの規則 + ローカルLLM"]
    K3 --> L["backend/news.json と frontend/public/news.json を出力"]
```

### 2-2. 技術スタック

| 領域                | 技術・ツール                           | 用途                                               |
| :------------------ | :------------------------------------- | :------------------------------------------------- |
| バックエンド言語    | Python 3.13+                           | ニュース収集・フィルタリング・DB管理               |
| パッケージ管理 (BE) | uv                                     | 仮想環境と依存パッケージの管理                     |
| HTTP / XML解析      | httpx, BeautifulSoup4, lxml            | RSSフィード取得およびXMLパース                     |
| ローカルLLM         | Ollama (Gemma 4 26B-A4B), httpx        | 2次フィルターの判定 (Y / N の出力確率を読む)・見出しの整形 |
| LLM連携 / スキーマ  | openai (AsyncOpenAI), Pydantic         | Gemini API / OpenRouter呼び出しとJSON検証          |
| データベース        | SQLite (`news_data.db`)                | 収集済み記事・判定結果の永続化と重複排除           |
| 画像生成            | Pillow, budoux (Python)                | Discord に付けるまとめの画像の描画・日本語文節改行 |
| フロントエンド      | TypeScript 6.0, Vite 8, qrcode, budoux | 一覧・サイネージ画面の構築・QRコード生成・日本語文節改行 |
| パッケージ管理 (FE) | pnpm                                   | フロントエンド依存パッケージの管理                 |
| 定期実行            | cron (部のPC), GitHub Actions          | 毎朝の収集・判定と、画面の組み立て                 |
| 配信                | GitHub Pages, Discord Webhook          | 一覧・サイネージの公開と、Discord への投稿         |

---

## 3. ディレクトリ構成

バックエンドとフロントエンドを単一リポジトリで管理しています

```text
itl-news/
├── .github/workflows/pages.yml       # 画面を GitHub Pages に配信する (5-4)
├── .gitattributes
├── .gitignore
├── .prettierrc
├── README.md
├── run.py                            # バックエンドとフロントエンドを同時起動するルートランチャー
│
├── docs/
│   ├── annotation-guideline.md       # 人手判定の判定者向け手引き (「iTLらしいか」だけを問う)
│   ├── itl-criteria.md               # iTLとの関連を明文化した判定基準 (LLMへの指示の元)
│   ├── related-work-summary.md       # 関連研究の要約 (観点ごとの知見と、本研究の独自性)
│   ├── related-work.md               # 関連研究の文献一覧と、本文を読めるリンク
│   └── images/                       # README・PR用のスクリーンショット
│
├── logo-proposals/                   # ロゴ案の SVG・PNG と一覧画像 (中身は logo-proposals/README.md)
├── tools/
│   ├── annotation/
│   │   └── setup_sheets.gs           # 人手判定用スプレッドシートの準備・回収を行うApps Script
│   ├── demo-video/
│   │   ├── index.html                # 中間発表用のデモ動画 (CSSアニメーション。ブラウザで開くとそのまま再生)
│   │   ├── render.mjs                # index.html を1コマずつ撮影し、ffmpeg で MP4 にする
│   │   ├── narration.json            # 読み上げの原稿 (場面ごとの開始秒・字幕用の文・読み上げ用の文)
│   │   ├── voices.json               # 読み上げに使う声の一覧 (モデルと、声の説明文)
│   │   ├── tts_qwen.py               # 原稿を Qwen3-TTS で読み上げる
│   │   ├── tts_irodori.py            # 原稿を Irodori-TTS で読み上げる
│   │   ├── speech_check.py           # 読み上げを Whisper で書き起こし、原稿と合わない行を作り直すための判定
│   │   ├── gen_bgm.py                # ACE-Step 1.5 で BGM (歌なし) を作る
│   │   └── build_narrated.py         # 読み上げに合わせて場面の長さを伸ばし、読み上げと BGM を混ぜた版を作る
│   └── logo-animation/
│       ├── index.html                # 黒い背景からロゴを作図していく12秒のアニメーション (canvas。ブラウザで開くと繰り返し再生)
│       ├── render.mjs                # index.html を1コマずつ撮影して音なしの MP4 にし、音を合わせる時刻を out/cues.json に書き出す
│       └── make_sound.py             # cues.json の時刻に合わせて効果音と和音を合成し、out/sound.wav にする
│
├── backend/                          # バックエンド (Python / uv)
│   ├── .python-version
│   ├── pyproject.toml
│   ├── uv.lock
│   ├── run_fresh.bat                 # reset_run.py をダブルクリックで実行するためのバッチ
│   ├── daily_run.sh                  # 部のPCで毎日動かし、news.json と news-archive.json を news-data ブランチに上げて Discord に投稿する (5-4)
│   ├── feed_candidates.txt           # フィードの見直しで比べる候補フィードの一覧 (survey_feeds.py が読む)
│   ├── source_overrides.json         # ローカルLLMによるサイトの分類の誤りを、手で上書きするファイル (4-2 の7)
│   ├── tests/                        # pytest のテストと、出力を比べる正解ファイル (golden/)
│   └── src/                          # バックエンドのソースコード
│       ├── main.py
│       ├── config.py                 # パス・User-Agent・保持日数・LLM判定件数の上限などの共有設定
│       ├── console.py                # Windowsのコンソールで日本語を出力するための設定
│       ├── fileio.py                 # 一時ファイル経由の安全な書き出し・CSV書き出し
│       ├── rss.py                    # 20種のRSSフィード取得・XMLパース処理
│       ├── filter.py                 # 1次(正規表現)・2次(API)フィルター処理
│       ├── local_llm.py              # 2次フィルターのローカルLLM (Ollama) での判定処理
│       ├── rejudge.py                # DBの記事をローカルLLMで判定し直すスクリプト
│       ├── notify_discord.py         # 新しく選ばれた記事を Discord の Webhook に投稿するスクリプト
│       ├── news_card.py              # その日のニュースを1枚の画像 (PNG) にまとめる。Discord の投稿に付ける
│       ├── selection.py              # Discord の投稿と画像、サイネージに載せる記事を、おすすめ度の順に並べ、見出しの似た記事を除き、上位の話題の偏りを抑える
│       ├── jst.py                    # 日時を日本時間で「12月6日 (日)」「媒体名 ・ 時刻」の形にする
│       ├── headline.py               # 表示用の見出しをプログラムで整える (媒体名・配信元・ページ番号・全角英数字)
│       ├── headline_llm.py           # 見出しの先頭・末尾のコーナー名などの飾りを、ローカルLLMで取る
│       ├── recommend_llm.py          # 関係ありの記事に、iTLの学生におすすめしたい度合い (おすすめ度) をローカルLLMで付ける
│       ├── sources.py                # 記事のサイトの分類から、記事を除くか・媒体名をどう表示するかを決める
│       ├── source_llm.py             # Googleニュース経由の見慣れないサイトを、ローカルLLMでサイトごとに分類する
│       ├── event_llm.py              # サイネージと Discord の上位に入る記事どうしが、同じ出来事かをローカルLLMで判定する
│       ├── topic_llm.py              # サイネージで回す記事に、分野のタグ (AI・情報技術・セキュリティ・法・政策・国際) をローカルLLMで付ける
│       ├── url_resolver.py           # Google系URLから元記事URLへの展開処理
│       ├── database.py               # SQLiteの初期化・保存・news.json出力処理
│       ├── check_db.py               # DB登録件数・フィルター通過数の統計表示スクリプト
│       ├── dump_rss.py               # RSS取得時点の記事一覧をファイルに書き出すスクリプト
│       ├── export_annotation.py      # 人手判定用の記事一覧CSVと照合用CSVを書き出すスクリプト
│       ├── itl_criteria.py           # LLMに渡すiTLとの関連の判定基準 (docs/itl-criteria.md の要約)
│       ├── judge_ollama.py           # 照合用CSVの記事をOllamaのローカルLLMで判定するスクリプト (比較用)
│       ├── judge_gemini.py           # 照合用CSVの記事を2次フィルターと同じGeminiで判定するスクリプト (比較用)
│       ├── evaluate.py               # 人手判定を正解として、判定者間の一致度と各判定方式の精度を出すスクリプト
│       ├── survey_feeds.py           # 今のフィードと候補フィードを、iTLと関係ある記事の量で比べるスクリプト
│       └── reset_run.py              # 既存DB・JSONを削除してクリーン再実行するスクリプト
│
└── frontend/                         # フロントエンド (Vite / TypeScript / pnpm)
    ├── index.html                    # スマホ・PC向けの一覧 (入口)
    ├── signage.html                  # サイネージ用のスライドショー
    ├── package.json
    ├── pnpm-lock.yaml
    ├── tsconfig.json
    ├── vite.config.ts                # 2つの画面を組み立てる。どのパスに置いても動くよう、ファイルの参照を相対にする
    ├── public/                       # バックエンドが書き出すnews.json、ファビコン・アイコン・OGP 画像、関連研究の要約のページ (related-work.html)
    └── src/                          # フロントエンドのソースコード
        ├── list.ts / list.css        # 一覧: 日付ごとに新しい順に並べ、同じ見出しの記事は1つにする
        ├── signage.ts / signage.css  # サイネージ: NewsMonitorクラスによるスライドショー・記事の切り替え
        ├── news.ts                   # news.json の型と読み込み (2つの画面で共通)
        ├── title-layout.ts           # 見出しの文節分割・禁則・1文字ずつの表示・字詰め
        ├── qr.ts                     # 記事URLのQRコード生成とキャッシュ
        └── format.ts                 # 媒体名の分離・日時の表示形式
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
| `judged_by`          | TEXT     |                           | 2次フィルターで判定したモデル名 (1次で除外した記事は NULL)   |
| `discord_posted_at`  | TEXT     |                           | Discord に投稿した日時 (未投稿は NULL)                       |
| `headline`           | TEXT     |                           | 表示用に整えた見出し (まだ整えていない記事は NULL。`title` は元のまま残す) |
| `recommend_score`    | REAL     |                           | おすすめ度 (1.0〜5.0。関係ありの記事だけに付ける。まだ付けていない記事は NULL) |
| `is_related`         | INTEGER  | NOT NULL                  | iTLの学びに関係あるかの最終判定フラグ (1: True, 0: False)     |
| `reason`             | TEXT     |                           | LLMによる判定理由または除外・エラー理由                      |
| `word_filter_passed` | INTEGER  |                           | 1次フィルター通過フラグ (1: Passed, 0: Failed)               |
| `ai_filter_passed`   | INTEGER  |                           | 2次フィルター通過フラグ (1: Passed, 0: Failed, NULL: 未実施) |
| `created_at`         | TEXT     | DEFAULT CURRENT_TIMESTAMP | データベースへの挿入日時                                     |

### 4-2. 収集・フィルタリング仕様

1. **RSS収集 (`backend/src/rss.py`)**
    - Googleニュース検索 (4本)、PR TIMES (新着)、Yahoo!ニュース、Livedoor (IT)、ITmedia、ASCII.jp、GIGAZINE、日経クロステック、CNET Japan、Security NEXT、ZDNET Japan、Web担当者Forum、窓の杜、NHKニュースの計20フィードから記事を取得
    - Googleニュース検索は、IT全般 (「情報 OR IT OR セキュリティ OR AI」) に加え、IT系の媒体からは届きにくい法 (著作権・個人情報・不正アクセスなど)・政策 (デジタル庁・AI規制・スマホ新法など)・国際関係 (偽情報・経済安全保障・輸出規制など) の3本を使う。この3本は関連度順で古い記事も混ざるため、`when:2d` で直近2日に絞る
    - 公開日時 (`pubDate`、RSS 1.0 では `dc:date`) が7日 (`MAX_ARTICLE_AGE_DAYS`) より古い記事は、更新の止まったフィードや過去記事の再配信を避けるため処理対象から外す。公開日時が読めない記事は判断できないため残す
    - RSSの `description` を要約として保存する。HTML・PR TIMES の画像や表の参照を除き、Web担当者Forum は本文全体を配信しているため本文の部分だけを使い、先頭300文字 (`MAX_DESCRIPTION_CHARS`) に切る。Googleニュースはタイトルと媒体名のリンクだけ、Yahoo!ニュースは配信がないため保存しない。今は保存するだけで、フィルターには使っていない
2. **1次フィルター (`backend/src/filter.py`)**
    - 記事タイトルをUnicode NFKC正規化した上で、IT・AI・セキュリティ関連キーワードの正規表現 (`KEYWORDS_PATTERN`) に一致する記事のみを通過させる
    - 英字キーワード (Google、OpenAI、AI、ITなど) は、前後に英字が続く場合は一致させない。「THE MANZAI」の `AI` のように、別の英単語の一部に一致するのを防ぐため。`AI` と `IT` は大文字だけに一致させる
3. **2次フィルター (`backend/src/local_llm.py`・`backend/src/filter.py`)**
    - 判定に使うLLMは、実行のたびに次の順で選ぶ。どれで判定したかは記事ごとに `judged_by` に残す
        1. ローカルLLM (Ollama の `gemma4:26b-a4b`): 届けばこれを使う。判定方式の比較で最も良かった方式で、iTLの判定基準 (`itl_criteria.py`) を渡し、1件ずつ `Y` / `N` の出力確率から「関係ある」の確率を読んで0.5以上を関係ありとする。件数の上限はかけず、終わったらモデルをVRAMから外す
        2. API (Gemini / OpenRouter): ローカルLLMに届かず、APIキーがあれば使う (4-3)
        3. どちらも使えなければ2次フィルターを飛ばし、1次フィルター通過記事は保存せずに次回実行時に判定する
    - APIでは、1次フィルター通過記事のうち、1回の実行につき先頭100件 (`LLM_MAX_ARTICLES_PER_RUN` で変更可) までを判定する (残りは次回実行時に処理)
    - APIでは、デフォルトで最大20件 (`LLM_BATCH_SIZE`) ずつまとめてバッチ判定を行い、Pydantic (`BatchNewsAnalysis`) で `id`・`is_related`・`reason` の配列JSON出力を検証する
    - 日次クォータ超過や通信失敗で判定できなかった記事はDBに保存せず、次回実行時に再判定する
4. **URL展開 (`backend/src/url_resolver.py`)**
    - 2次フィルターを通過した記事のうち、`news.google.com/rss/articles/...` や `google.com/url?q=...` 形式のURLを元記事URLへ展開して `resolved_url` に保存する
    - 外部サイトへの任意リダイレクトやプライベートIPへのアクセスを禁止し、2次通過分のみ低負荷で解決する
5. **見出しの整形 (`backend/src/headline.py`・`backend/src/headline_llm.py`)**
    - 一覧・サイネージ・Discord に出す見出しを整える。元のタイトル (`title`) はそのまま残し、整えた見出しを `headline` に記録する
    - プログラムで整えるもの: 末尾の「 - 媒体名」、Yahoo!ニュースの末尾の配信元 (「（共同通信）」。媒体名の側に「Yahoo!ニュース（共同通信）」として移す)、ページ番号 (「（1/2 ページ）」「（2ページ目）」)、適時開示の日付、繰り返し見つかったサイト名 (「|セキュリティニュースのセキュリティ対策Lab」など)、全角の英数字 (括弧や記号は全角のまま)
    - ローカルLLMで取るもの: 先頭や末尾のコーナー名・連載名・銘柄コードなど、形がばらばらな飾り (「【流行語大賞】」「ルクレ[648A]：」「（窪田真之）」など)。【速報】【独自】[PR] のように記事の性質を示す印は残す
    - LLMには、括弧や「：」「｜」が先頭・末尾にある見出しだけを回す (第1回・第2回の約1,770件のうち約16%)。LLMの出力は、元の見出しの先頭と末尾を切っただけ (連続した一部) で、半分より短くなっていないときだけ使う。言い換え・言葉の追加・途中の削除があれば元の見出しを使う
    - ローカルLLMに届かないときはプログラムの分だけで表示し、LLMの分は次に届いたときに整える
6. **おすすめ度 (`backend/src/recommend_llm.py`)**
    - 関係ありの記事に、iTLの学生におすすめしたい度合いを 1.0〜5.0 のスコアで付け、`recommend_score` に記録する。Discord では、このスコアの高い順に並べる (5-4)
    - 判定の「関係ある確率」は、関係ありの記事ではほぼ 1.00 にそろい、並べ替えに使えない。そこで見出しを見せて1から5の数字1文字で答えさせ、数字ごとの出力確率で重み付けした平均をスコアにする
    - 5 は「社会の仕組みやルールが変わる、またはこれまでになかった出来事で、その日いちばんの話題になりうるもの」(新しい法律・規制・判決、国や数百万人規模の漏えい・サイバー攻撃、AIと著作権・収益の新しいルールなど)、4 は「はっきり関わる重要な出来事だが、続報や、同じ種類のことのくり返し」(企業ごとの漏えい、事件の第二報など。解説・読み物・コラムも4まで)、2 は「関わりが薄い、または見出しから話がわかりにくい」(製品の細かな更新、株価、勉強会の告知、企業の宣伝など)。指示文の全文は `recommend_llm.py` にある
    - 2026-12-06 の関係ありの記事120件で試したところ、最高裁の判断・大規模な漏えい・耐量子暗号の政府勧告などが上に、勉強会の告知・株式市況・企業の宣伝が下に来た (120件を約1分)
    - 2026-12-07 に5の基準を厳しくした。それまでは企業ごとの漏えいの報道もほぼ5になり、関係ありの917件のうち180件が5、Discord の上位10件がすべて 5.00 だった。12-07 の朝の141件で比べると、5は34件から13件 (9%) に減り、企業ごとの漏えいは4に、解説・読み物は4以下に下がった。全件を新しい基準で付け直した
    - 1件ずつ付けるため、同じニュースでも見出しの書き方で点が揺れる (12-07 の 109シネマズの記事は 3.1〜4.2)。上位の多くは 5.00 にそろうため、上位10件の中の順番は公開日時で決まる
    - ローカルLLMに届かないときは付けず、次に届いたときに付ける
7. **サイトの分類 (`backend/src/sources.py`・`backend/src/source_llm.py`)**
    - Googleニュースの検索は、どのサイトの記事でも返すため、海外の個人サイト・機械翻訳のようなサイト・投資情報のサイトも混ざる。これらの記事を、一覧・サイネージ・Discord から除く
    - 決まった除外リストでは新しく出てくるサイトを落としきれず、アドレスの国名 (.kr など) やパス (/ja/) で決めるとロイター・Bloomberg・聯合ニュースなどまで落ちた。そこで、関係ありの記事のサイト (元記事URLのホスト) を、ローカルLLMでサイトごとに分類する
    - 分類するのは、`.jp` でも直接取得しているフィードのサイトでもないサイト。`.jp` は日本に住所のある組織しか登録できないため、海外のサイトが混ざる心配が小さい
    - 媒体名・アドレス・見出しの例 (3件) を見せ、次の5つから記号1文字で答えさせ、出力確率のいちばん高いものを使う。「それ以外」の記事を除く
        - 日本の報道機関・出版社 (地方紙・業界紙・専門メディア・地域のニュースサイトを含む) / 官公庁・大学・団体 / 企業 / 外国の報道機関の日本語版 / それ以外 (個人のブログやSNS、まとめ・転載・ニュースアプリ、投資情報、外国の政府の広報、誰でも投稿できるサイト)
    - 媒体名が日本語・英字で読めない (「조선일보」など) サイトは、日本語での名前も出させ、表示に使う (朝鮮日報)
    - 分類はサイトごとに `sources` テーブルに記録し、同じサイトは聞き直さない。元記事URLに展開できていない記事は、サイトがわからないため除かない
    - LLMの誤りは `backend/source_overrides.json` に `{"ホスト": {"category": "excluded", "note": "理由"}}` の形で書いて上書きする。分類の名前は `sources.CATEGORIES` にある
    - 2026-12-11 に、それまでの関係ありの2,553件のサイト99個で試した。21サイト・51件 (2%) を除き、Vietnam.vn・TradingView・Moomoo・tikr・Investing.com・note・X などが入った。Vietnam.vn と HackerNoon はLLMが外国の報道機関としたため、上書きのファイルで除いた。指示を直す前は、静岡新聞 (アットエス)・リスク対策.com・地域のニュースサイトも「それ以外」になっていたため、報道機関の説明に地方紙・業界紙・地域のニュースサイトを足した
    - ローカルLLMに届かないときは分類せず、分類していないサイトの記事はそのまま出す
8. **同じ出来事の判定 (`backend/src/event_llm.py`)**
    - サイネージの20件と Discord の上位10件に、言い方の違う同じニュースが並ばないよう、上位を選ぶときに出会う記事の組を1組ずつローカルLLMに渡し、同じ出来事なら Y、違えば N で答えさせる。Y の確率 (Y と N の確率の比) が0.5以上なら、後から来た記事を上位にも後ろにも入れない
    - 見出しの2文字ずつの組の重なり (`selection.is_similar`) では、言い方が大きく違うと見落とす。しきい値を下げると、別の会社の情報漏えいどうしを同じとみなしてしまうため、意味まで見て判定させる
    - 判定は組ごとに `same_events` テーブルに記録し、聞き直さない。判定が入ると上位の顔ぶれが変わり新しい組に出会うため、まだ判定していない組がなくなるまで (最大5回) 選び直して聞く。`news.json` の書き出しと Discord の投稿は、記録した判定を使い、LLMには聞かない
    - 2026-12-18 の部のPCのDBで試した。サイネージの20件には、米4州が AI 企業を提訴した話が6件 (言い方の違う見出し)、OpenAI が AI 規制の連邦機関を提案した話と、G20 で AI 規制の対立が鮮明になった話が2件ずつ入っていたが、それぞれ1件になった。321組で102秒だった。同じ出来事とした組に、別の出来事を取り違えたものはなかった
    - 候補の見出しを並べて同じものを1つ選ばせるやり方も試したが、同じ出来事の見出しが2つ並ぶと確率が割れ、提訴の話が3件残ったため、やめた
    - ローカルLLMに届かないときは判定せず、まだ判定していない組は別の出来事とみなす (見出しの重なりだけで除く)
9. **分野のタグ (`backend/src/topic_llm.py`)**
    - サイネージで、見出しを読まなくても話題の種類がわかるように、`#AI` `#セキュリティ` のようなタグを出す。分野は AI・情報技術 (AI以外)・セキュリティ・法・政策・国際の5つ
    - 話の中心にある分野を記号1文字 (A〜E) で答えさせ、記号ごとの出力確率が0.25以上の分野を、確率の高い順に付ける。多くの記事は1つで、迷ったときだけ2つになる。結果は `topics` 列にキーをカンマでつないで記録し、聞き直さない
    - 2026-12-11 の部のPCのDBで、サイネージの20件に付けた。17件は1つの分野が0.9以上で、「英、サイバー攻撃の身代金支払い禁止へ」は法・政策0.52・セキュリティ0.48で2つになった。分野ごとに当てはまるかを Y / N で聞くやり方では、ほとんどの記事に3〜4個付いて見分けがつかなかったため、やめた
    - 付けるのはサイネージで回す記事 (10 の `signage_rank`) だけ。関係ありの記事は直近72時間で約1,200件あり、すべてに付けるとLLMに聞く回数が多すぎる。20件で約36秒だった (GPUがほかの人のモデルで埋まり、ほぼCPUで動いたとき)
    - ローカルLLMに届かないときは付けず、サイネージではタグを出さない
10. **JSON出力 (`backend/src/database.py`)**
    - `is_related = 1` の記事を `created_at DESC` 順で抽出し、`COALESCE(resolved_url, url)` を `url` として `backend/news.json` および `frontend/public/news.json` に書き出す
    - 画面が読むファイルを軽くするため、この2つには判定してから14日以内の記事 (`config.NEWS_JSON_DAYS`) と、サイネージで回す記事だけを入れる。改行や字下げも入れない
    - 過去の記事も含めた全件は `backend/news-archive.json` に書き出す。news.json と一緒に news-data ブランチに上げるので、部のPCの DB のほかに GitHub にも残る。Pages には配信しない
    - 媒体名を `source`、整えた見出しを `headline`、おすすめ度を `recommend_score`、分野のタグのキーを `topics` (付けていなければ空の配列) として加える。媒体名は、Googleニュース経由はタイトル末尾の「 - 媒体名」、それ以外はRSSのURLのホストから決める (`rss.source_name`)
    - サイネージで回す20件に、回す順を `signage_rank` (1〜20) として付ける。ほかの記事は `null`。選び方は `selection.pick_for_signage` で、直近48時間に公開された記事から Discord と同じ選び方 (おすすめ度順・似た見出しと同じ出来事 (8) を除く) で選び、サイバー攻撃・情報漏えいの記事は6件までにして続けて出ないように並べる。直近の記事が20件に満たないとき (朝の実行が止まっていたときなど) は、新しい順に20件を候補にする
    - サイトの分類 (7) で除くサイトの記事は書き出さない。Discord に流す記事も同じように除く
    - 整えた見出しが同じ記事は、新しいものを1つだけ書き出す。Googleニュース経由と Yahoo!ニュースの直接のように、同じニュースが別の経路から届くとURLが違うため、URLでの重複排除をすり抜けるため

### 4-3. 外部API連携仕様

ローカルLLMに届かないときに使うAPIです。環境変数の設定状態に応じて、OpenAI互換クライアント (`AsyncOpenAI`) の接続先を自動切り替えします

| 項目             | Gemini API (優先)                                                                                     | OpenRouter API (フォールバック)                                         |
| :--------------- | :---------------------------------------------------------------------------------------------------- | :---------------------------------------------------------------------- |
| 判定条件         | `GEMINI_API_KEY` が設定されている場合                                                                 | `GEMINI_API_KEY` が未設定かつ `OPENROUTER_API_KEY` が設定されている場合 |
| エンドポイント   | `https://generativelanguage.googleapis.com/v1beta/openai/`                                            | `https://openrouter.ai/api/v1`                                          |
| デフォルトモデル | `gemini-2.5-flash-lite` (`GEMINI_MODEL` で変更可)                                                     | `openrouter/free`                                                       |
| バッチサイズ     | 1リクエストあたり最大20件 (`LLM_BATCH_SIZE` で変更可)                                                 | 1リクエストあたり最大20件 (`LLM_BATCH_SIZE` で変更可)                   |
| 並列数 / 待機    | 無料枠: 並列数1・4.5秒待機 (`2.5-flash` は12.5秒) / 有料枠 (`GEMINI_PAID=true`): 並列数5・0.1秒待機   | 並列数3・0.5秒待機                                                      |
| リトライ         | 一時的エラー (429 / 500 / 503 / 504) 時に指数バックオフで最大5回 (有料枠は3回 / 日次制限時は即時中断) | 一時的エラー時に指数バックオフで最大3回 (日次制限時は即時中断)          |

### 4-4. フロントエンド表示・操作仕様

画面は2つある。どちらも同じ `news.json` を読む

一覧 (`index.html`。スマホ・PC向けの入口)

- 記事を公開日時の新しい順に並べ、日付 (今日・昨日・それより前は月日と曜日) ごとに区切る。日付の見出しは、すりガラスの帯でスクロール中も上に残る
- 見出しと、媒体名・配信時刻を表示する。行全体が記事へのリンクで、新しいタブで開く
- 同じ見出しの記事 (Yahoo!ニュースと元の媒体など、別の経路から届いたもの) は1つにする (`news.json` の時点でまとめてあるが、念のため画面でもまとめる)
- 見出しは `budoux` で文節の切れ目にだけ改行の候補を入れ、単語の途中で折り返さない
- 開いたときと、別のアプリやタブから戻ってきたときに `news.json` を読み直す
- 横幅は最大42remで、PCでは中央に寄せる
- 見出しの「iTL News」の前にロゴを出す。ファビコン、スマホのホーム画面用のアイコン (`manifest.webmanifest`)、リンクを共有したときの OGP 画像は `frontend/public/` に置いている。ロゴの候補と元の素材は `logo-proposals/` にある
- ロゴの図形は、目で感じる中心が黒い正方形の中心に来るように置いている。目で感じる中心は、図形の外形の中心と、背景の黒との色の差 (CIELAB の ΔE) で重みを付けた重心の中間とした。赤は白より色の差が大きく、重く数える。採用候補の元の配置から、右へ 0.5、上へ 1.7 (136 の座標で) 動かした。PNG (`icon-512.png`・`apple-touch-icon.png`・OGP 画像の中のロゴ・`backend/src/assets/logo-dark.png`) は `favicon.svg` から描き出している

サイネージ (`signage.html`)

- 画面と同じ場所にある `news.json` (開発中は `frontend/public/news.json`) を5秒間隔でポーリングし、未生成時の待機表示およびバックエンドによる更新時の自動再描画に対応
- 記事取得後は10秒間隔で自動スライドショー再生。`news.json` のうち `signage_rank` の付いた20件だけを、その順に回す。一巡は約3分半で、休み時間に前を通る人の目に何度か入る。すべての記事 (12/11 で1,928件) を回していたときは一巡に5.4時間かかり、目に入るのはほぼ無作為な1枚だった。`signage_rank` のない古い `news.json` なら、すべての記事を回す
- 白・黒・アクセント赤 (`#e83421`) の3色によるライトテーマで、幾何学図形の上にすりガラスのパネルを重ねたレイアウト
- 背景の赤い円は、一日の太陽の動きに合わせて動く (`frontend/src/sun.ts`)。朝は右下から昇り、正午ごろ右上の高いところへ来て、夕方は右下へ沈み、夜は上の端が画面の下に少しのぞく。日の出・日の入りの時刻は、市ヶ谷田町キャンパスの緯度・経度からその日の値を計算する (簡略式で数分の誤差)。その軌道に、周期の違う3つの波 (47・113・271秒) を重ねた揺らぎを加え、同じ動きをくり返さないようにする。風景に溶け込む画面として、見つめなくても時間の流れと「生きている」感じが伝わることをねらう。動きを減らす設定 (`prefers-reduced-motion`) のときは揺らぎを付けず、1分ごとに位置だけを合わせる
- 画面サイズに応じてルートのフォントサイズを変え、1920×1080 を基準に全要素を比例拡縮する
- 記事タイトル末尾の「 - 媒体名」を分離し、見出しとは別に媒体名と配信時刻 (当日は時刻のみ) を表示する
- 見出しは `budoux` による日本語文節単位のグルーピングと `text-wrap: balance` で自然な位置に改行し、文字数に応じて3段階に縮小する
- パネル上部の左に分野のタグ (`#法・政策` `#セキュリティ` など)、右に時計を表示する。何枚目かは下のシークバーでわかるため、記事番号は出さない
- パネル右下に記事URLの透過SVG QRコード (`qrcode` パッケージでローカル生成・隣接スライド先読み) を表示し、スマートフォンからの閲覧に対応
- パネルの左下の外にロゴと「iTL News」を、右下の外に一覧ページのアドレスを `https://` を除いた短い形で出す。前を通る人がスマホで打ち込めるようにするため。アドレスは開いているページの場所から作るので、配信先を移しても直さなくてよい
- 下部のシークバーは記事ごとのセグメントで構成し、表示中セグメントの塗りで残り時間を示す
- `ArrowRight` / `ArrowLeft` キーで前後スライド移動、`Space` キーまたは画面ホバーで一時停止・再開、シークバーのセグメントクリックで任意スライドへジャンプ可能

### 4-5. 人手判定用データの書き出し (`backend/src/export_annotation.py`)

フィルターの精度を評価する正解データを作るため、RSSを取得した時点の記事一覧を研究メンバーに目視で判定してもらう

- 取得した全記事から、公開から7日より古い記事とURLの重複を除き、シード固定でシャッフルしてIDを振る
    - 並びが乱数順なので、先頭から何件で止めても、全体から偏りなく選んだ記事になる。判定者には「上から順に、できるところまで」と頼める
- `--exclude <前の回の_key.csv>` で、前の回と同じ記事 (URLかタイトルが同じもの) を除く
- 判定者用CSV (`annotation_<日時>.csv`) と照合用CSV (`_key.csv`) を分けて出力する
    - 判定者用: `ID`・`媒体`・`タイトル`・`URL`・`公開日時`・`関係ある`・`関係ない`・`微妙`・`備考`
    - 照合用: 元URL・展開後URL・1次フィルター通過・DB上のLLM判定と理由
    - 判定者がシステムの判定に引っ張られないよう、判定者用CSVにはシステムの判定を含めない
- `関係ある`・`関係ない`・`微妙` はチェックボックス用の列で、1行に1つだけ付ける。どれにも付いていない行は未判定として区別できる
- Googleニュース経由の記事は、判定者がリンク先を開きやすいよう元記事URLへ展開して出力する
- 取得日時・件数・シードは `_meta.json` に残し、同じ並び順を再現できるようにする

Google スプレッドシートでの準備と回収 (`tools/annotation/setup_sheets.gs`)

判定者1人につき1つのファイルを作る。先頭の `sharedRows` 件 (round2 は100件) は2人とも判定して一致度を測り、それより後は ID の奇数・偶数で分担する。判定者用ファイルには担当の行だけを表示する。2人の判定が分かれた記事は、3人目が最終判断する。判定者には細かい基準を与えず「iTLらしいか」だけを問う ([判定の手引き](docs/annotation-guideline.md))。学生の感覚を正解データとし、明文化した基準 ([iTLとの関連の判定基準](docs/itl-criteria.md)) で動くLLMなどと比べるため

1. 新しいスプレッドシート (親ファイル) を作り、「ファイル → インポート」で判定者用CSVを読み込んで、タブ名を `判定` にする
2. 「拡張機能 → Apps Script」に `setup_sheets.gs` を貼り付け、`CONFIG` に判定者の名前・回 (`round`)・試行の件数 (`pilotRows`、0 なら試行なし)・2人とも判定する件数 (`sharedRows`、null なら全件) を書く。メールアドレスは空でよく、その場合は「リンクを知っている全員が編集可」で共有する (メールアドレスを書く場合も、リポジトリには入れない)
3. 親ファイルを開き直すと出る「人手判定」メニューから、次の順に実行する
    1. 判定タブを整える: チェックボックス、二重チェックと判定済みの行の色、進み具合、URLのリンク化、判定基準タブ、集計用のタブを作る
    2. 判定者用ファイルを作って共有する: 判定タブと判定基準タブだけを写したファイルを判定者ごとに作り、チェックボックスと備考の列以外を保護して共有する。リンクで共有したファイルは、そのリンクを本人にだけ送る
    3. 試行を始める: 先頭の `pilotRows` 件だけを表示する
    4. 本番を始める: 担当の行をすべて表示する (`pilotRows` が0なら、判定者用ファイルを作った時点で表示済み)
    5. 判定を回収する: 各判定者の判定を親ファイルの `A`・`B` タブに値として写す
    6. 共有を止める: 回収を終えたら、判定者用ファイルのリンク共有と編集権限を外す
4. 親ファイルの `比較` タブで状態が「不一致」の行に最終判断を付ける。分担した行は状態が「分担」になり、担当者の判定がそのまま正解になる。`一致度` タブに一致率と Cohen の κ が出る
5. `比較` タブを「ファイル → ダウンロード → カンマ区切り形式 (.csv)」で保存し、`evaluate.py` で各判定方式と比べる (6-2)
6. 照合用CSV (`_key.csv`) は親ファイルにだけ取り込み、判定者には渡さない

---

## 5. セットアップ・実行方法

### 5-1. 環境変数の設定

`backend/.env` ファイルを作成し、ローカルLLMの接続先やAPIキーを設定します

```env
# 任意: ローカルLLM (Ollama) の接続先とモデル (デフォルト: http://localhost:11434 / gemma4:26b-a4b)。届けばAPIより優先する
# OLLAMA_BASE_URL=http://localhost:11434
# OLLAMA_MODEL=gemma4:26b-a4b

# Gemini API を使用する場合 (ローカルLLMに届かないときに使う)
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

# 任意: 新しく選ばれた記事を Discord に投稿する場合の Webhook のURL (秘密の値。リポジトリには入れない)
# DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/...  (複数のサーバーに流すときはカンマで区切って並べる)
# 任意: Discord の投稿から誘導する一覧ページのURL (?from=discord を付けて開かせる)
# NEWS_PAGE_URL=https://<ユーザー>.github.io/itl-news/
# 任意: Discord の投稿者のアイコンの画像のURL (デフォルト: NEWS_PAGE_URL の場所の icon-512.png)
# DISCORD_AVATAR_URL=https://...
```

別のPCの Ollama を使う場合は、ssh でポートを転送して `OLLAMA_BASE_URL` に指定します (例: `ssh -N -L 11435:localhost:11434 <ユーザー>@<ホスト>` を開いたまま `OLLAMA_BASE_URL=http://localhost:11435`)。届かなければAPIで判定するため、APIキーだけでも動きます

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

#### 5-3-2. フロントエンドの起動 (一覧・サイネージ表示)

```bash
cd frontend
pnpm install
pnpm dev
```

起動後にコンソールへ表示されるローカルURL (例: `http://localhost:5173/`) にブラウザでアクセスすると一覧が、`signage.html` (例: `http://localhost:5173/signage.html`) を開くとサイネージ画面が表示されます

### 5-4. 毎日の実行と GitHub Pages での配信

スマホやサイネージからURLを開くだけで見られるよう、画面を GitHub Pages に置きます。判定に使うローカルLLMは部のPCにしかないため、収集と判定は部のPCで行い、できた `news.json` だけを GitHub に上げます

```mermaid
flowchart LR
    A["部のPC: cron (毎日4:00、日本時間)"] --> B["daily_run.sh: git pull のあと、収集・判定・見出しの整形・おすすめ度 (main.py)"]
    B --> C["news.json を news-data ブランチに上書き"]
    B --> G["新しく選ばれた記事を、まとめの画像を付けて Discord に投稿 (notify_discord.py)"]
    C --> D["GitHub Actions (毎日5:00、日本時間): 画面と news.json を組み立て"]
    D --> E["GitHub Pages"]
    E --> F1["一覧をスマホ・PCで開く"]
    E --> F2["サイネージがURLを開く"]
```

- Discord への投稿は、`backend/.env` に `DISCORD_WEBHOOK_URL` があるときだけ行う。投稿を始める前にたまっていた記事を流さないよう、直近48時間に判定した記事に限る
- 複数のサーバーに流すときは、`DISCORD_WEBHOOK_URL` にURLをカンマで区切って並べる。どこか1か所に投稿できたら投稿済みとして記録する (失敗した先に合わせて次回また流すと、投稿できた先に同じ記事が2回出るため)
- Discord では、記事をおすすめ度の高い順に並べ (4-2 の6)、先に並べた記事と見出しの似た記事は除く。上位10件では、言い方の違う同じ出来事の記事も除く (4-2 の8)。同じニュースを別の媒体が別の言い方で書いたものを、上位に何度も並べないため。見出しの2文字ずつの組の重なり (少ないほうの組の数に対する割合) が 0.5 以上なら似ているとする。2026-12-06 の記事では、同じニュースの言い換えは 0.5 以上で、別のニュースで 0.5 を超えたのは1組だけだった
- 上位10件に入れるサイバー攻撃・情報漏えいの記事は3件までにし、残りはその後ろに回す。この話題は数が多く、おすすめ度も高く付きやすいため、上位がこれだけで埋まってしまう (2026-12-07 の朝は、流した125件のうち60件がこの話題で、上位10件がすべてこれだった)。この話題かどうかは、見出しの言葉 (サイバー・不正アクセス・漏えい・流出・ランサムなど) で見分ける。12-07 の125件では、言葉で拾った60件はすべてこの話題で、拾えなかったこの話題の記事もなかった
- 本文の最後に、残りの件数と一覧ページのURLを、リンクの文字ではなくURLそのままで出す。埋め込みの最下部には、動いているコードのコミット (短いハッシュと日時) を小さく出し、どの時点の選び方で投稿したかを確かめられるようにする。埋め込みの左の帯は、iTL の赤だと警告のように強く見えるため、一覧の文字と同じ黒 (`#111111`) にしている
- Discord の投稿には、その日の記事の上位をまとめた画像 (1080×1350、一覧の画面と同じ白・黒・赤の配色) を付ける。画像は Pillow で描き、日本語フォントは部のPCの Noto Sans CJK を使う。フォントが見つからないときは、画像を付けずに文字だけで投稿する。画像の左上の「iTL News」の前には、ロゴ (`backend/src/assets/logo-dark.png`) を入れる
- 投稿者のアイコンは、`NEWS_PAGE_URL` の場所に置いたロゴ (`icon-512.png`) にする。`DISCORD_AVATAR_URL` を書けば、別の画像に差し替えられる
- `news-data` ブランチには `news.json` だけを置き、毎回1コミットで上書きする。記事データの履歴は main にもたまらない
- 画面 (`frontend/`) を main に push したときも、Actions が組み立て直す。手動で動かすときは Actions の画面から `Pages` を実行する
- Actions は、リポジトリの変数 `PAGES_ENABLED` が `true` のときだけ動く。無料プランの GitHub Pages は公開リポジトリでしか使えないため、公開してから有効にする

始めるときの手順

1. 部のPCにリポジトリを clone し、`backend/` で `uv sync` する。push できるよう、このリポジトリだけに書き込める deploy key を登録する
2. 手元の `news_data.db` を部のPCの `backend/` に写す (これまでの判定を引き継ぐ。写さなければ最初から集め直す)
3. 部のPCで `crontab -e` を開き、`0 4 * * * <cloneした場所>/backend/daily_run.sh >> <ログの場所>/daily_run.log 2>&1` を足す
4. GitHub の Settings → Pages で Source を「GitHub Actions」にし、Settings → Secrets and variables → Actions → Variables で `PAGES_ENABLED` を `true` にする
5. 一覧は `https://<ユーザー>.github.io/itl-news/`、サイネージ画面は `https://<ユーザー>.github.io/itl-news/signage.html` で開ける

部のPCのGPUは他の人も使っているため、実行は使われにくい早朝にしている。GPUが埋まっているときは、ローカルLLMがCPUで動いて遅くなる (1件約6.5秒) が、判定の結果は変わらない

見た目を変えたあとに、Discord への投稿を試しに流す

Webhook のURLは部のPCの `backend/.env` にしかないため、部のPCで流す。`--test` を付けると、題名に「(テスト)」が付き、投稿済みの記事も含めて並べる。投稿済みとして記録しないので、次の朝の投稿には影響しない。判定やおすすめ度は付け直さず、DB にある結果をそのまま使う

```bash
# 手元のPCから (ssh の接続先は部のPCに合わせる)
ssh <ユーザー>@<部のPC> 'cd <cloneした場所> && git pull --ff-only && cd backend && .venv/bin/python src/notify_discord.py --test'
```

main に push したコードは、`git pull` で部のPCに取り込んでから流す。まとめの画像だけを手元で確かめるなら、手元の `backend/` で `uv run src/news_card.py 出力.png` を実行する (手元の DB の記事で描く)

---

## 6. コマンドリファレンス

### 6-1. ルート (リポジトリ直下)

| コマンド                | 説明                                                                  |
| :---------------------- | :-------------------------------------------------------------------- |
| `uv run run.py`         | バックエンド (`src/main.py`) とフロントエンド (`pnpm dev`) を並列起動 |
| `uv run run.py --reset` | DB・JSONを初期化する `src/reset_run.py` とフロントエンドを並列起動    |
| `uv run run.py --host`  | フロントエンドの Vite サーバーに `--host` を渡して並列起動            |

### 6-2. バックエンド (`backend/` ディレクトリ)

| コマンド                                                    | 説明                                                                                                                                                                                                                                                                        |
| :---------------------------------------------------------- | :-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `uv sync`                                                   | `pyproject.toml` と `uv.lock` に基づき仮想環境へ依存パッケージをインストール                                                                                                                                                                                                |
| `uv run src/main.py`                                        | 未処理記事の収集・1次/2次フィルター判定・DB保存・URL展開・見出しの整形・`news.json` 更新を実行                                                                                                                                                                              |
| `uv run src/check_db.py`                                    | DBの合計件数および1次/2次フィルター通過件数の統計を表示                                                                                                                                                                                                                     |
| `uv run src/rejudge.py`                                     | DBにある1次フィルター通過記事を、ローカルLLM (Ollama) で今の判定基準で判定し直し、news.json を書き出し直す。判定基準を変えたあとに使う。ローカルLLMに届かなければAPIは使わずに止める                                                                                                                                         |
| `uv run src/notify_discord.py`                              | 直近48時間に関係ありと判定し、まだ投稿していない記事を Discord の Webhook (`DISCORD_WEBHOOK_URL`) に投稿し、投稿済みとして記録する。おすすめ度の高い順に10件まで並べ (サイバー攻撃・情報漏えいの記事は3件まで)、残りは件数を出す。まとめの画像を付ける。`--test` は投稿済みの記事も含めて見た目だけ確かめる (記録しない) |
| `uv run src/news_card.py <出力先.png>`                      | DBの最近の記事から、Discord に付けるまとめの画像だけを作る (投稿はしない)。見た目を確かめるときに使う |
| `uv run src/dump_rss.py`                                    | RSSを取得した時点の記事一覧を `rss_snapshot.jsonl` に上書き出力 (DB・LLMには触れない)                                                                                                                                                                                       |
| `uv run src/dump_rss.py --format csv`                       | 同じ一覧をBOM付きCSV (`rss_snapshot.csv`) で出力。`-o` で出力先を指定できる                                                                                                                                                                                                 |
| `uv run src/export_annotation.py`                           | 人手判定用の `annotation_<日時>.csv` と、システム判定を記録した `_key.csv`・`_meta.json` を出力。`--exclude <_key.csv>` で前の回と同じ記事を除く                                                                                                                                                                             |
| `uv run src/judge_ollama.py <_key.csv> --model <名前>`      | 照合用CSVの全記事をOllamaのモデルで判定し、`<接頭辞>_ollama_<モデル>.csv` に「関係ある」の確率を出力。`--model` は複数指定でき、`--base-url` で接続先を変えられる                                                                                                           |
| `uv run src/judge_gemini.py <_key.csv>`                     | 照合用CSVの全記事を2次フィルターと同じ仕組みで判定し、`<接頭辞>_gemini_<モデル>_<指示文>.csv` に出力。指示文は本番の `current` と判定基準に基づく `itl` (`--prompt` で選ぶ。デフォルトは両方)。出力があれば、判定に失敗した記事だけを判定し直す                             |
| `uv run src/survey_feeds.py collect <接頭辞>`               | 今のフィードと `feed_candidates.txt` の候補から直近7日の記事を集め、`<接頭辞>_key.csv` (判定用) と `<接頭辞>_feeds.json` を出力。続けて `judge_ollama.py` で判定する (7-6)                                                                                                  |
| `uv run src/survey_feeds.py report <接頭辞> --model <名前>` | 判定結果をフィードごとに集計し、1日あたりの件数・関係ある率・関係ある件数・今のフィードにない関係ある件数を表示                                                                                                                                                             |
| `uv run src/evaluate.py <比較タブ.csv> <_key.csv>`          | 判定者間の一致率・κと、人手判定を正解とした各方式 (正規表現・DB上のGemini・`_ollama_*.csv`・`_gemini_*.csv`) の正解率・適合率・再現率・F1・AUCを表示。`--pred 名前=パス` で判定を追加、`--maybe-as` で微妙の扱い、`--errors N` で外した記事、`-o` で記事ごとの比較CSVを出力 |
| `uv run src/reset_run.py`                                   | 既存の `news_data.db` と `news.json` を削除し、最初からクリーン再実行                                                                                                                                                                                                       |
| `./daily_run.sh`                                            | 部のPCの cron から1日1回動かす。`git pull`・`src/main.py` のあと、`news.json` を `news-data` ブランチに上げ、`src/notify_discord.py` で Discord に投稿する (5-4)                                                                                                                                                         |
| `run_fresh.bat`                                             | Windows環境で `src/reset_run.py` をダブルクリックで実行するバッチ                                                                                                                                                                                                           |
| `uv run pytest`                                             | テストを実行する。出力の正解ファイルを作り直すときは `UPDATE_GOLDEN=1` を付ける                                                                                                                                                                                             |

### 6-3. フロントエンド (`frontend/` ディレクトリ)

| コマンド       | 説明                                                                |
| :------------- | :------------------------------------------------------------------ |
| `pnpm install` | フロントエンドの依存パッケージをインストール                        |
| `pnpm dev`     | Viteの開発用ローカルサーバーを起動                                  |
| `pnpm build`   | TypeScriptの型チェックと本番向け静的ファイルビルド (`dist/` へ出力) |
| `pnpm preview` | ビルド済み `dist/` のローカルプレビューサーバーを起動               |

### 6-4. デモ動画 (`tools/demo-video/` ディレクトリ)

Windows の Edge と ffmpeg を使う。ブラウザで `index.html` を開くと、そのまま再生される (`?t=秒` でその時点から)

| コマンド                              | 説明                                                         |
| :------------------------------------ | :----------------------------------------------------------- |
| `npm install`                         | 撮影用の playwright-core をインストール                      |
| `node render.mjs [出力.mp4]`          | 1920×1080・30fps の MP4 に書き出す (デフォルト: `out/demo_silent.mp4`) |
| `node render.mjs --workers 8`         | 区間を分けて8つのブラウザで同時に撮る (コア数の多いマシンで速くなる) |
| `node render.mjs --still 秒,秒,...`   | 指定した時点の静止画を `frames/` に保存する (確認用)         |

読み上げと BGM を付けた版は、音声を GPU のあるマシン (部のPC) で作り、手元で組み立てる。`out/` の動画は `demo_<声の名前>_<BGMの名前>.mp4` (無音版は `demo_silent.mp4`) とし、途中のファイルは `out/work/` に置く

1. GPU のマシンで、`voices.json` の声ごとに読み上げを作り、できた `lineNN.wav` を `voice/<声の名前>/` に置く。どちらも1行ずつ Whisper で書き起こし、原稿と合わない行は作り直す (`faster-whisper`・`librosa`・`soundfile` が要る)
    - Qwen3-TTS: `python tts_qwen.py narration.json voices.json 声の名前 出力先` (`qwen-tts` が要る)
    - Irodori-TTS: `python tts_irodori.py narration.json voices.json 声の名前 出力先 --repo Irodori-TTSのフォルダ` (Irodori-TTS のリポジトリで `uv sync` 済みであること)
    - 声の説明文で作る声は、1行目を説明文だけで作り、残りの行はその1行目をお手本にして声をそろえる。話し方の指示 (はっきり、など) は付けない。付けると速さや抑揚が不自然になったため
2. GPU のマシンで ACE-Step 1.5 のリポジトリに `gen_bgm.py` を置いて `uv run python gen_bgm.py 出力先` を実行し、使う曲を `bgm1.wav`・`bgm2.wav` のように置く
3. 手元で `python build_narrated.py 声の名前 [--bgm bgm1]` を実行し、`out/demo_<声の名前>_<BGMの名前>.mp4` を作る。読み上げが場面より長いところは、その場面のアニメーションをゆっくり再生して合わせる。BGM だけ差し替えるときは `--skip-video` で映像の撮り直しを省ける。映像はコア数の多いマシンで `render.mjs --timemap out/work/timemap_<声の名前>.json --workers 8` で撮り、`out/work/video_<声の名前>.mp4` として置いてもよい

### 6-5. ロゴの作図アニメーション (`tools/logo-animation/` ディレクトリ)

Windows の Edge と ffmpeg を使う。ブラウザで `index.html` を開くと繰り返し再生される (`?t=秒` でその時点の画面)

| コマンド                                  | 説明                                                              |
| :---------------------------------------- | :---------------------------------------------------------------- |
| `npm install`                             | 撮影用の playwright-core をインストール                           |
| `node render.mjs [--fps 60]`              | 1920×1080 の音なしの MP4 (`out/logo_silent.mp4`) と `out/cues.json` を書き出す |
| `node render.mjs --still 秒,秒,...`       | 指定した時点の静止画を `out/` に保存する (確認用)                 |
| `uv run --with numpy make_sound.py`       | `out/cues.json` から音 (`out/sound.wav`) を合成する               |

最後に、映像と音を合わせる

```bash
ffmpeg -y -i out/logo_silent.mp4 -i out/sound.wav -c:v copy -c:a aac -b:a 192k -shortest -movflags +faststart out/itl-news-logo.mp4
```

見た目は、静止画ではなく仕上がった動画からコマを取り出して確かめる。続けて描くと canvas の設定が前のコマから残るため、静止画と動画で結果が変わることがある

---

## 7. 課題・今後の予定

開発中のメモとして、現在の課題と検討事項を記録しています

### 7-1. 課題 (Problems)

- OpenRouterの無料API (`openrouter/free`) ではモデルによってJSON / Pydantic形式での安定した応答が得られない場合がある
- Gemini の無料枠は、`gemini-2.5-flash-lite` で1日20リクエストまで (2026年12月に確認。日本時間17時にリセット)。20件ずつのバッチでは1日400件しか判定できない。バッチを大きくすると、`gemini-2.5-flash` では100件のバッチが45秒の制限時間内に返らないことがあった
- 正規表現による1次フィルターの精度調整 (誤検知や取りこぼしの改善)
- iTLの学びに密接に関わるニュースの量が、まだ足りているか分からない
    - 2026-12-02 にフィードを見直し、法・政策・国際関係の Googleニュース検索3本と、日経クロステック・CNET Japan・Security NEXT を足した (7-6)。足したあとの効果は、毎日の実行が1週間ほどたまってから、フィードごとの関係ある率で確かめる
    - 取りこぼしの大きな原因は、フィードより1次フィルターのほうにある (次の項目、7-2)
- 1次フィルターのキーワードと、APIで判定するときの指示がIT・AI・セキュリティ寄りで、iTLの学びのうち法・政策・国際関係・メディアの記事 (著作権、ダークパターン、輸出規制など) を取りこぼしている。第1回の851件では、Gemma 4 が関係ありとした記事の33%を正規表現が落としていた (7-2)。ローカルLLMでの判定は [iTLとの関連の判定基準](docs/itl-criteria.md) を使っているので、1次フィルターをなくすかを第2回の人手判定で決める
- ローカルLLMでの判定は、株価の記事など、AI企業の名前が出るだけの記事も「関係ある」にしがちで、甘めの可能性がある。2026-12-06 の朝は、1次フィルターを通った602件のうち563件 (94%) を関係ありとした。第2回の人手判定と比べて確かめる。Discord では、関わりの薄い記事がおすすめ度で下に回るようにした (4-2 の6)
- 一覧に出す記事に、件数や日数の上限がない。一覧は日付ごとに区切ってあるので、今は上限なしのままにしている。サイネージは直近48時間の上位20件に絞った (2026-12-11、4-2 の10)
- 同じニュースが媒体違いで2回出ることがある
    - 別の経路から届いた同じ記事 (Googleニュース経由と Yahoo!ニュースの直接の「OpenAIがAppleを反訴」など) は、整えた見出しが同じになるため、`news.json` を書き出すときに1つにした (2026-12-05、4-2 の10)
    - 別の媒体が別の言い方で書いた同じニュース (共同通信の配信と日経の記事など) は、Discord では見出しの似ている度合いで除くようにした (2026-12-06、5-4)。2026-12-06 の朝は「109シネマズ」の不正アクセスが言い方を変えて6回以上届いていた。一覧とサイネージでは、まだまとめていない。似ている度合いだけでは、別の会社の漏えいどうし (「不正アクセスで個人情報漏えい」が重なる) を同じとみなすおそれがあるため、まとめるならLLMに同じ話かを判定させる
    - 2026-12-06 の Discord では、見出しの長さが違う「109シネマズ」の2件が上位10件に残った。ただ、同じニュースが複数の媒体から届くのは、それだけ大きく報じられている印とも読めるため、今はこれ以上まとめない (2026-12-06 に決めた)。目立って困るようなら、上位10件を決めるときだけLLMに同じ話かを判定させる
    - サイネージの20件に同じ話が4件入るなど目立ったため、サイネージと Discord の上位を決めるときだけ、LLMに同じ出来事かを判定させるようにした (2026-12-18、#23、4-2 の8)。一覧では、まだまとめていない

### 7-2. TODO

- 人手判定による正解データの作成 (第1回は完了。第2回は 2026-12-05 に判定者2人に依頼し、回収待ち)
    - 判定の手引き・共通部分 (一致度の算出用、100件) と分担部分の分け方・スプレッドシートの準備は済んでいる (4-5)
    - LLMはタイトルのみで判定しているため、判定者もタイトルで判断し、迷ったときだけリンクを開く
    - 回収したら、一致度 (κ) と、Gemma 4・正規表現などの精度を `evaluate.py` で出す
- 第1回の851件を Gemini で判定し終える (`judge_gemini.py`。無料枠では1日に約20リクエストしか送れないため、数日に分ける)。2次フィルターをローカルLLMにしたため、今は保留している
- 要約 (description) を判定に使うかを検証する。要約はRSSから保存するところまでできている (4-2)
    - 判定者には「タイトルで判断して」と頼んでいるため、LLMだけが要約を読むと人手判定と前提がずれる。タイトルのみとタイトル+要約の両方でLLMに判定させ、人手判定とどちらがよく合うかを `evaluate.py` で比べてから決める。合うなら、次の回は判定者にも要約を見せる
    - 第1回の851件は要約を保存する前に取得したため、比べるには記事ページの `og:description` から集め直す
    - 予備比較で Gemma 4 26B-A4B が外した記事の多くは、情報が足りないのではなく「グローバル教養」をどこまで含めるかの線引きの問題だった。こちらは要約ではなく判定基準の書き方で直す
    - 要約のないYahoo!ニュース・Googleニュースは、使う場合は記事ページの `og:description` で補う
    - 記事全文は使わない。記事ページの取得 (有料記事、利用規約、アクセス間隔、サイトごとの本文の取り出し) の手間が大きく、入力が20〜50倍になる割に、要点は冒頭に書かれているため効果が小さい
- 1次フィルター (正規表現) の扱いを、2次フィルターの方式に合わせて決める
    - ローカルLLMで判定するなら、全件をLLMに回せる (851件を約5分) ため、1次フィルターはなくしてよい。要約を正規表現に入れる手間もかけない
    - 第1回の851件で、今の正規表現と Gemma 4 26B-A4B の判定を比べた (2026-12-05)。Gemma 4 が関係ありとした431件のうち141件 (33%) を正規表現が落としていた。ダークパターン・著作権・改正法・輸出停止・スパイウェア・総当たり攻撃など、キーワードを含まないが iTL に関わる記事が多い。逆に正規表現を通って Gemma 4 が関係ないとした記事は24件 (セールや株価など)
    - この比較の Gemma 4 の判定は、判定基準を学部のコピーに沿わせる前 (2026-12-02) のもの。人手判定のある記事は少なく (第1回の試行の19件)、人手で関係ありとされて正規表現が落とした記事は1件だった。第2回の人手判定で、1次フィルターをなくした場合の再現率と適合率を測ってから決める
    - ローカルLLMに届かないPCで Gemini の無料枠を使うなら、1日のリクエスト数が少ないため件数を絞る1次フィルターが必要。その場合は要約も対象にして取りこぼしを減らす (誤検知は増えるので、適合率と再現率を `evaluate.py` で確かめる)
- 高精度な有料API (Gemini有料枠など) における応答速度・判定精度の検証
- 2次フィルターの判定方式の比較 (7-4)。今はローカルLLM (Gemma 4) を優先し、届かなければAPIで判定している (4-2)。第2回の人手判定で測り直して確かめる
- 判定の定期実行と news.json の配信を始める (5-4)
    - 部のPCでは 2026-12-06 から毎日4:00 (日本時間) に動く (clone・deploy key・cron は 2026-12-05 に登録済み)。Discord には今は試験用のサーバーに投稿している
    - 残りは、リポジトリを公開して Pages を有効にし、部のPCの `.env` に `NEWS_PAGE_URL` を書くこと。Discord の投稿先を本番のサーバー (サークルか学部の非公式サーバー。許可を取ってから) に移すこと
    - できれば判定者が人手判定を終えてから公開する。LLMの判定を見ると、判定がそれに引っ張られるおそれがあるため
- 2次フィルターをAPIにする場合の節約 (7-5)
- 国際ニュースの扱いを決める
    - iTLの「グローバル教養」をどこまで広く取るかは線引きが難しい。一方で、大学生の教養・時事として国際ニュースは広く載せたい
    - 予備比較でLLMが外した記事の多くもこの線引きの問題で (TPP、宇宙ビジネスなど)、LLMは国際ニュースを広く「関係ある」としがち (7-4、7-6)
    - 案1: 判定基準の「グローバル」を広げ、国際ニュース全般を関係あるとする。仕組みは変わらないが、iTLとの関連という基準がぼやけ、人手判定でも「微妙」が増える
    - 案2: iTLとの関連の判定とは別に「時事・教養」の枠を設ける。NHK国際などの見出しを判定にかけずに、決まった割合 (5枚に1枚など) で表示する。iTLとの関連の基準をはっきり保ったまま、国際ニュースを広く載せられる
    - 案3: LLMに「iTLと関係ある / 時事・教養 / 関係ない」の3区分で判定させる。表示の割合を区分ごとに決められるが、人手判定と評価も3区分に合わせ直す必要がある
    - 人手判定の結果で、判定者が国際ニュースにどんな判定を付けたか (関係ある・微妙のどちらが多いか) を見てから決める
- 画面の配信先を GitHub Pages のままにするか、Vercel に移すかを決める
    - 今の画面は静的サイト (Vite で組み立てた画面と `news.json`) で、サーバーの処理はない。どちらでも中身は変わらない
    - Vercel の良い点: URL が短い (`itl-news.vercel.app` など)、push ごとにプレビューのURLができる、あとから小さなサーバーの処理 (短縮URLの転送、閲覧数の記録など) を足せる
    - Vercel で気をつける点: 無料の Hobby プランは非商用に限られる (ゼミ・サークルの用途なら問題ないはず)。毎朝の `news.json` の更新に合わせて配信し直すため、部のPCから Deploy Hook を呼ぶ仕組みが要る
    - 独自ドメインは今はない。取るなら GitHub Student Developer Pack の無料ドメインを確かめる
    - 移すときは、部のPCの `NEWS_PAGE_URL` を書き換える (サイネージのアドレスの表示は自動で変わる)
- フッター左側の記事詳細エリア (AI要約・関連タグ・文脈解説) の実装
- 見出しの整形の見直し (4-2 の5。2026-12-05 に実装)
    - 実際の96件では、LLMに回した19件のうち多くで飾りが取れた (約1.3秒/件)。「| インサイト | ABeam Consulting」のように残るものもあるため、繰り返し見つかる形はプログラムの規則に足していく
- Discord の投稿を見やすくする
    - その日の記事の上位をまとめた画像を添えるようにした (2026-12-05、5-4)。記事はおすすめ度の高い順に並べる (2026-12-06)。本文の記事一覧と内容が重なるため、実際の投稿を見て、本文を短くするか (件数と一覧へのリンクだけにするなど) を決める
    - 画像は Instagram と同じ 4:5 にしたので、週1回のまとめの画像にも使い回せる (1週間で選ばれた記事から選ぶ仕組みは別に要る)
- その日のニュースを紹介するアシスタント
    - ローカルLLMで、その日に選ばれた記事をまとめ、「今日はこういうことがありました」と紹介する文章を作る。一覧の先頭や Discord の投稿に載せる
    - 学部のキャラクターに話させる案もある。キャラクターを使うには学部の許可が要る。LLMの要約は記事にないことを書くおそれがあるため、元の見出しから外れていないかを確かめる仕組みと、AIが書いたことの表示が要る
- SNSへの自動投稿
- 学生が目の端で見て興味を引かれるようにする (2026-12-11 に決めた、プロジェクト全体の目標)
    - 今の状態 (12/11 の `news.json`): サイネージは1,928件をすべて10秒ずつ回し、一巡に5.4時間かかる。前を通る人が見るのはほぼ無作為な1枚で、その4割はおすすめ度3未満。見出しは中央値40字・上位1割は65字以上で、一目で読める十数字を大きく超える。44%がサイバー攻撃・漏えいの記事
    - 進め方 (12/11): A と D をやる。C は計画に入れる。B は見本画像 (大きく出す言葉と小さい見出し) を見て、やめた。E は後で
    - 案A (やった、#22): サイネージで回す記事を絞る。直近1〜2日のおすすめ度上位20件ほどを、同じ話題が続かないよう並べる (Discord の選び方 `selection.py` を使う)。一巡が数分になり、休み時間に何度か目に入る
    - 案B: 一目で読める言葉を大きく出す。見出しから「7年間」「170万件」「著作権」のような目を引く言葉をLLMに選ばせ、見出しの上に大きく置く。見出しの一部 (連続した文字列) のときだけ使い、記事にない言葉や大げさな言い換えは出さない
    - 案C (計画に入れる): 学生の暮らしに近い記事を上に出す。LINE・Instagram・スマホ・アルバイト・就職活動・大学など、学生が自分のことと感じる記事に、おすすめ度で重みを付ける
    - 案D (やった、#25。形ではなく、分野名をハッシュタグのように出すことにした): 分野を形で示す。法・AI・セキュリティ・国際などを、幾何学の記号 (円・三角・四角) と位置で表し、読まなくても周辺視野で話題の種類がわかるようにする
    - 案E: 新しい記事が届いたときだけ、背景の赤い円が静かに変化するなど、見つめなくても「今日の新しいニュースがある」と感じられる動き
    - 効果は、QRコードと一覧のアドレスに入口ごとの印 (`?from=signage` など) を付けて、どの記事が開かれたかで測る。ただしアクセスは少ないと見込むので、それだけでは足りない
    - 画面がどれくらい見られているかを測る方法を考える。候補: 休み時間に前を通る人と、画面に顔を向けた人を手で数える (変更前後で同じ時間帯に)。サイネージの横のカメラで、顔の向きだけをその場で数えて画像は残さない (大学の許可と掲示が要る)。人感センサーで前を通った人数だけを数える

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
| Gemini                        | 汎用LLM (文章生成)                | ローカルLLMに届かないときの2次フィルター                                                                          |
| Jev (TypeSafe AI)             | 意思決定モデル (API)              | 選択肢と確率を返す。料金は安いがウェイトリスト制で、日本語の精度と内部構造は未公開                                |
| ローカルLLM (LLM-as-Jev 方式) | 汎用LLMを意思決定モデルとして使う | `Y` / `N` の出力確率を読む (`judge_ollama.py`)。VRAM 16GBのGPUで Gemma 4 26B-A4B が動き、851件を約5分で判定できた。現在の2次フィルター |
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
- Gemini 2.5 Flash (本番の指示文) は、無料枠の制限で判定できた382件だけで、適合率 0.987・再現率 0.818・F1 0.894。本番の指示文はIT寄りのため、正規表現と同じく法・政策・国際関係の記事を取りこぼす傾向がある。全件と、判定基準に基づく指示文での判定は未了

### 7-5. 2次フィルターをAPIにする場合の節約案

まだ実施しない。2次フィルターをAPIにすると決めた場合に検討する

前提として、1日に正規表現を通る約300件のタイトルを `gemini-2.5-flash-lite` に送る今の使い方なら、課金しても費用は月に数十円程度の見込み (料金は変わりうる)。課金する場合は節約の効果は小さく、無料枠の場合は費用ではなく1日のリクエスト数 (20回) が制約になる

精度を落とさずに減らせるもの

- 判定理由 (`reason`) の出力をなくすか短くする。出力の大半を占め、出力は入力より単価が高い。理由はフロントエンドに表示しておらず、JSONで判定の後に書かせているため判定の精度にも効いていない。DBで判定を見直す手がかりを残すなら、「関係ある」記事だけに短く付けさせる
- Gemini の Batch API を使う。結果がすぐ返らない代わりに料金が半額になる。1日1回の定期実行なら遅れても困らない
- 同じニュースが別のURL (Googleニュース経由と元の媒体など) で届いたものを、タイトルの正規化で重複として除く

精度への影響を `evaluate.py` で確かめてから使うもの

- 1リクエストあたりの件数 (`LLM_BATCH_SIZE`) を大きくする。共通の指示文を送る回数が減り、無料枠では最も効く (100件ずつなら1日2,000件)。大きくするほど結果の欠けや精度の低下、時間切れが起きやすい (`gemini-2.5-flash` の100件で時間切れを確認)。50件・100件で測ってから決める
- `gemini-2.5-flash` を使う場合は、思考 (thinking) を止める。思考の分も出力として課金される (`flash-lite` はもともと思考しない)
- 安い判定と組み合わせる。ローカルLLMや正規表現で「ほぼ確実に関係ない」記事はAPIに送らず、迷う記事だけを送る。ただしローカルLLMを動かせるなら、それだけで足りる可能性もある

ローカルLLMにする場合は費用ではなく速度を見る。Gemma 4 26B-A4B で851件を約5分 (1件0.38秒) で、1日1回の実行には十分。速くするなら、Ollama の並列数を上げる、小さいモデル (Gemma 4 12B で約4分) を使う。要約を入力に加える場合は測り直す

### 7-6. フィードの見直し

`survey_feeds.py` で、今のフィードと候補フィード (`backend/feed_candidates.txt`) を、iTLと関係ある記事の量で比べる。判定はローカルLLMでタイトルだけを見るため、人手判定のような正解ではなく、フィードどうしを比べる目安として使う

```bash
cd backend
uv run src/survey_feeds.py collect feed_survey_20261202
uv run src/judge_ollama.py feed_survey_20261202_key.csv --model gemma4:26b-a4b
uv run src/survey_feeds.py report feed_survey_20261202 --model gemma4:26b-a4b
```

2026-12-02 の結果 (候補27本、重複を除いて1,706件、Gemma 4 26B-A4B で約12分)。新規/日は、今のフィードでは届いていない関係ある記事の1日あたりの件数

| フィード                                                                | 件/日 | 関係ある率 | 新規/日 | 判断                                  |
| ----------------------------------------------------------------------- | ----- | ---------- | ------- | ------------------------------------- |
| Google検索 (法: 著作権・個人情報・不正アクセス・サイバー犯罪・誹謗中傷) | 51    | 100%       | 49      | 追加                                  |
| Google検索 (国際関係: 偽情報・経済安全保障・輸出規制・サイバー攻撃)     | 54    | 98%        | 51      | 追加                                  |
| Google検索 (政策: デジタル庁・AI規制・スマホ新法・電気通信事業法など)   | 23    | 100%       | 23      | 追加                                  |
| 日経クロステック                                                        | 45    | 74%        | 33      | 追加                                  |
| CNET Japan                                                              | 30    | 73%        | 21      | 追加                                  |
| Security NEXT                                                           | 10    | 95%        | 9       | 追加                                  |
| ITmedia AI+                                                             | 18    | 90%        | 13      | 保留                                  |
| 総務省・デジタル庁                                                      | 7〜20 | 65〜86%    | 6〜13   | 見送り (会議の案内や事務連絡が中心)   |
| NHK 国際                                                                | 20    | 40%        | 7       | 保留 (国際ニュースの扱いを決めてから) |
| 今の PR TIMES                                                           | 42    | 33%        | -       | 残す                                  |

- LLMは国際ニュースを広く「関係ある」としがちで (「核兵器禁止条約」なども関係ありとした)、国際系のフィードの関係ある率は高めに出ている
- フィードを足して、1日に届く記事は約250件増えた。2次フィルターを Gemini の無料枠にすると判定が追いつかない。また画面に出る記事が増えるため、表示する件数や新しさで絞ることも考える
- 候補ごとの結果は `feed_candidates.txt` のコメントに残している
