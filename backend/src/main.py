import asyncio
import os
import sys
from dotenv import load_dotenv

# Windowsでのエンコーディングエラー対策
if sys.platform.startswith('win'):
    try:
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    except AttributeError:
        pass

from database import (
    initialize_database,
    filter_cached_urls,
    save_articles,
    get_unresolved_related_urls,
    update_resolved_urls,
    export_related_articles_to_json,
)
from rss import fetch_rss_articles, filter_recent_articles
from filter import run_primary_filter, run_secondary_filter_async
from url_resolver import resolve_urls_async

# .env ファイルから環境変数をロード
load_dotenv()

DEFAULT_MAX_ARTICLE_AGE_DAYS = 7


def export_json_files():
    """DBに保存された関連記事をバックエンド用とフロントエンド用のJSONへ出力する。"""
    print("フロントエンド用のJSONファイルを出力中...")
    export_related_articles_to_json("news.json")
    try:
        export_related_articles_to_json("../frontend/public/news.json")
        print("フロントエンド（frontend/public/news.json）へのJSON書き出しが完了しました。")
    except Exception as e:
        print(f"フロントエンドへのJSON出力に失敗しました: {e}")


async def resolve_pending_existing_urls():
    """DB内の未展開Google系URLを展開して更新する。"""
    unresolved = get_unresolved_related_urls()
    if not unresolved:
        return
    print(f"未展開の関連記事URL ({len(unresolved)} 件) を展開しています...")
    url_map = await resolve_urls_async(unresolved)
    if url_map:
        update_resolved_urls(url_map)
        print(f"URL展開完了: {len(url_map)} / {len(unresolved)} 件")


async def main():
    print("ニュースフィルターパイプラインを開始します。")
    
    initialize_database()
    
    print("RSSフィードから記事を収集しています...")
    raw_articles = fetch_rss_articles()
    print(f"合計 {len(raw_articles)} 件の記事を取得しました。")

    max_age_days = float(os.environ.get("MAX_ARTICLE_AGE_DAYS", str(DEFAULT_MAX_ARTICLE_AGE_DAYS)))
    raw_articles, stale_count = filter_recent_articles(raw_articles, max_age_days)
    if stale_count:
        print(f"公開から {max_age_days:g} 日より古い記事 {stale_count} 件を除外しました。")

    if not raw_articles:
        print("取得した記事がないため、既存DBからJSONのみ更新して終了します。")
        await resolve_pending_existing_urls()
        export_json_files()
        return

    urls = [a["url"] for a in raw_articles]
    unprocessed_urls = filter_cached_urls(urls)
    
    articles_to_process = [a for a in raw_articles if a["url"] in unprocessed_urls]
    print(f"未処理の記事: {len(articles_to_process)} 件 （重複排除済）")
    
    if not articles_to_process:
        print("新着記事がないため、既存DBからJSONを更新して終了します。")
        await resolve_pending_existing_urls()
        export_json_files()
        return

    print("1次フィルター（正規表現）を実行中...")
    primary_filtered = run_primary_filter(articles_to_process)
    print(f"1次フィルター通過: {len(primary_filtered)} / {len(articles_to_process)} 件")
    
    primary_filtered_urls = {a["url"] for a in primary_filtered}
    rejected_articles = []
    for a in articles_to_process:
        if a["url"] not in primary_filtered_urls:
            a["is_related"] = False
            a["reason"] = "1次フィルター（キーワード不一致）により除外"
            a["word_filter_passed"] = False
            a["ai_filter_passed"] = None
            rejected_articles.append(a)
        else:
            a["word_filter_passed"] = True

    if rejected_articles:
        save_articles(rejected_articles)

    if not primary_filtered:
        print("1次フィルターを通過した記事がないため、LLM判定をスキップします。")
        await resolve_pending_existing_urls()
        export_json_files()
        return
    print("2次フィルター（LLM並列判定）を実行中...")
    
    # 急激なAPI制限やエラーを避けるための動作検証用件数制限 
    max_test_articles = 100
    if len(primary_filtered) > max_test_articles:
        print(f"※ 検証用に、1次フィルター通過記事のうち先頭 {max_test_articles} 件のみを判定します。（残りの記事は次回実行時に処理されます）")
        primary_filtered = primary_filtered[:max_test_articles]
        
    final_processed_articles = await run_secondary_filter_async(primary_filtered)

    succeeded_articles = [a for a in final_processed_articles if not a.get("llm_failed")]
    failed_count = len(final_processed_articles) - len(succeeded_articles)

    related_urls = [a["url"] for a in succeeded_articles if a["is_related"]]
    if related_urls:
        print(f"関連記事URL ({len(related_urls)} 件) を展開しています...")
        resolved_map = await resolve_urls_async(related_urls)
        for a in succeeded_articles:
            if a["url"] in resolved_map:
                a["resolved_url"] = resolved_map[a["url"]]
        print(f"URL展開完了: {len(resolved_map)} 件")

    for a in succeeded_articles:
        a["ai_filter_passed"] = a["is_related"]

    if succeeded_articles:
        print("判定結果をデータベースに保存しています...")
        save_articles(succeeded_articles)

    await resolve_pending_existing_urls()

    if failed_count > 0:
        print(f"※ {failed_count} 件はLLM判定に失敗したためDBへ保存せず、次回実行時に再判定します。")

    export_json_files()

    related_count = sum(1 for a in succeeded_articles if a["is_related"])
    print(f"処理が正常に完了しました。新規の情報関連記事: {related_count} 件")

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nユーザーによって処理が中断されました。")
        sys.exit(1)