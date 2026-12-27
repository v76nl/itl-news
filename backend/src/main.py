import asyncio
import sys
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv

from config import ARCHIVE_JSON_PATH, BACKEND_JSON_PATH, FRONTEND_JSON_PATH, NEWS_JSON_DAYS, llm_max_articles_per_run, max_article_age_days
from console import use_utf8_console
from database import (
    initialize_database,
    filter_cached_urls,
    save_articles,
    get_unresolved_related_urls,
    update_resolved_urls,
    export_related_articles_to_json,
)
from rss import fetch_rss_articles, filter_recent_articles
from filter import has_api_key, run_primary_filter, run_secondary_filter_async
import local_llm
from headline_llm import refine_pending_headlines
from recommend_llm import score_pending_articles
from source_llm import classify_pending_sources
from event_llm import check_same_events
from topic_llm import tag_pending_articles
from url_resolver import needs_resolution, resolve_urls_async

use_utf8_console()

# .env ファイルから環境変数をロード
load_dotenv()

PRIMARY_REJECT_REASON = "1次フィルター（キーワード不一致）により除外"


@dataclass
class JudgeSummary:
    related_count: int
    failed_count: int


def export_json_files():
    """DBに保存された関連記事を、バックエンド用とフロントエンド用のJSON (直近の記事) と、全期間のJSONへ出力する。"""
    print("フロントエンド用のJSONファイルを出力中...")
    export_related_articles_to_json(BACKEND_JSON_PATH, days=NEWS_JSON_DAYS)
    export_related_articles_to_json(ARCHIVE_JSON_PATH)
    try:
        export_related_articles_to_json(FRONTEND_JSON_PATH, days=NEWS_JSON_DAYS)
        print("フロントエンド（frontend/public/news.json）へのJSON書き出しが完了しました。")
    except Exception as e:
        print(f"フロントエンドへのJSON出力に失敗しました: {e}")


async def resolve_pending_existing_urls():
    """DB内の未展開Google系URLを展開して更新する。"""
    unresolved = [url for url in get_unresolved_related_urls() if needs_resolution(url)]
    if not unresolved:
        return
    print(f"未展開の関連記事URL ({len(unresolved)} 件) を展開しています...")
    url_map = await resolve_urls_async(unresolved)
    if url_map:
        update_resolved_urls(url_map)
        print(f"URL展開完了: {len(url_map)} / {len(unresolved)} 件")


def save_primary_rejected(articles: List[Dict[str, Any]], passed_urls: set):
    """1次フィルターを通らなかった記事を、LLM判定なしでDBに保存する。"""
    rejected = []
    for a in articles:
        a["word_filter_passed"] = a["url"] in passed_urls
        if not a["word_filter_passed"]:
            a["is_related"] = False
            a["reason"] = PRIMARY_REJECT_REASON
            a["ai_filter_passed"] = None
            rejected.append(a)
    if rejected:
        save_articles(rejected)


async def run_judge(articles: List[Dict[str, Any]]) -> Optional[List[Dict[str, Any]]]:
    """届くLLMで判定する。ローカルLLM (Ollama) を先に試し、届かなければAPIを使う。どちらも使えなければ None を返す。"""
    url, model = local_llm.base_url(), local_llm.model_name()
    if await local_llm.is_available(url, model):
        return await local_llm.run_local_filter_async(articles, url, model)
    print(f"ローカルLLM ({model} @ {url}) に届かないため、APIで判定します。")

    if not has_api_key():
        print("APIキーも設定されていないため、2次フィルターを飛ばします。")
        return None
    limit = llm_max_articles_per_run()
    if len(articles) > limit:
        print(f"※ API制限を避けるため、1次フィルター通過記事のうち先頭 {limit} 件のみを判定します。（残りの記事は次回実行時に処理されます）")
        articles = articles[:limit]
    return await run_secondary_filter_async(articles)


async def judge_with_llm(articles: List[Dict[str, Any]]) -> JudgeSummary:
    """LLMで判定し、判定できた記事だけを保存する。失敗した記事は保存せず次回に再判定する。"""
    print("2次フィルター（LLM判定）を実行中...")

    judged = await run_judge(articles)
    if judged is None:
        return JudgeSummary(related_count=0, failed_count=len(articles))
    succeeded = [a for a in judged if not a.get("llm_failed")]

    related_urls = [a["url"] for a in succeeded if a["is_related"]]
    if related_urls:
        print(f"関連記事URL ({len(related_urls)} 件) を展開しています...")
        resolved_map = await resolve_urls_async(related_urls)
        for a in succeeded:
            if a["url"] in resolved_map:
                a["resolved_url"] = resolved_map[a["url"]]
        print(f"URL展開完了: {len(resolved_map)} 件")

    for a in succeeded:
        a["ai_filter_passed"] = a["is_related"]

    if succeeded:
        print("判定結果をデータベースに保存しています...")
        save_articles(succeeded)

    return JudgeSummary(
        related_count=sum(1 for a in succeeded if a["is_related"]),
        failed_count=len(judged) - len(succeeded),
    )


async def process_new_articles(raw_articles: List[Dict[str, Any]]) -> Optional[JudgeSummary]:
    """未処理の記事を1次・2次フィルターにかけて保存する。LLM判定まで進まなかった場合は None を返す。"""
    if not raw_articles:
        print("取得した記事がないため、既存DBからJSONのみ更新して終了します。")
        return None

    unprocessed_urls = filter_cached_urls([a["url"] for a in raw_articles])
    articles_to_process = [a for a in raw_articles if a["url"] in unprocessed_urls]
    print(f"未処理の記事: {len(articles_to_process)} 件 （重複排除済）")

    if not articles_to_process:
        print("新着記事がないため、既存DBからJSONを更新して終了します。")
        return None

    print("1次フィルター（正規表現）を実行中...")
    primary_filtered = run_primary_filter(articles_to_process)
    print(f"1次フィルター通過: {len(primary_filtered)} / {len(articles_to_process)} 件")
    save_primary_rejected(articles_to_process, {a["url"] for a in primary_filtered})

    if not primary_filtered:
        print("1次フィルターを通過した記事がないため、LLM判定をスキップします。")
        return None

    return await judge_with_llm(primary_filtered)


async def main():
    print("ニュースフィルターパイプラインを開始します。")

    initialize_database()

    print("RSSフィードから記事を収集しています...")
    raw_articles = fetch_rss_articles()
    print(f"合計 {len(raw_articles)} 件の記事を取得しました。")

    max_age_days = max_article_age_days()
    raw_articles, stale_count = filter_recent_articles(raw_articles, max_age_days)
    if stale_count:
        print(f"公開から {max_age_days:g} 日より古い記事 {stale_count} 件を除外しました。")

    summary = await process_new_articles(raw_articles)

    await resolve_pending_existing_urls()
    # サイトの分類・見出しの整形・おすすめ度・同じ出来事かの判定・分野のタグは、ローカルLLMに届くときだけ行う。
    # 届かなければ、分類していないサイトの記事はそのまま出し、表示ではプログラムで整えた見出しを使い、
    # Discord ではスコアのない記事を新しい順に並べ、同じ出来事は見出しの重なりでだけ除き、サイネージではタグを出さない
    if await local_llm.is_available(local_llm.base_url(), local_llm.model_name()):
        await classify_pending_sources(local_llm.base_url(), local_llm.model_name())
        await refine_pending_headlines(local_llm.base_url(), local_llm.model_name())
        await score_pending_articles(local_llm.base_url(), local_llm.model_name())
        await check_same_events(local_llm.base_url(), local_llm.model_name())
        await tag_pending_articles(local_llm.base_url(), local_llm.model_name())
    if summary and summary.failed_count > 0:
        print(f"※ {summary.failed_count} 件はLLM判定に失敗したためDBへ保存せず、次回実行時に再判定します。")

    export_json_files()

    if summary:
        print(f"処理が正常に完了しました。新規の情報関連記事: {summary.related_count} 件")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nユーザーによって処理が中断されました。")
        sys.exit(1)
