"""複数のスクリプトで共有する設定値。パスは backend/ をカレントディレクトリとして実行する前提の相対パス。"""

import os

DB_PATH = "news_data.db"
BACKEND_JSON_PATH = "news.json"
FRONTEND_JSON_PATH = "../frontend/public/news.json"
# 画面が読む news.json に入れる日数。過去の記事も含めた全件は ARCHIVE_JSON_PATH に書き出す
NEWS_JSON_DAYS = 14
ARCHIVE_JSON_PATH = "news-archive.json"
# ローカルLLMによるサイトの分類 (sources.py) を、手で上書きするファイル
SOURCE_OVERRIDES_PATH = "source_overrides.json"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# 更新の止まったフィードや過去記事の再配信を処理対象から外すための、公開日時の上限
DEFAULT_MAX_ARTICLE_AGE_DAYS = 7
# API制限に急にかからないよう、1回の実行でLLMに判定させる記事数の上限 (残りは次回の実行で判定する)
DEFAULT_LLM_MAX_ARTICLES_PER_RUN = 100


def max_article_age_days() -> float:
    return float(os.environ.get("MAX_ARTICLE_AGE_DAYS", str(DEFAULT_MAX_ARTICLE_AGE_DAYS)))


def llm_max_articles_per_run() -> int:
    return max(1, int(os.environ.get("LLM_MAX_ARTICLES_PER_RUN", str(DEFAULT_LLM_MAX_ARTICLES_PER_RUN))))
