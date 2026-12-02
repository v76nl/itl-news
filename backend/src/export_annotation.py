import argparse
import asyncio
import csv
import json
import random
import sys
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from config import max_article_age_days
from console import use_utf8_console
from database import get_judgments_by_urls
from fileio import atomic_write, write_csv
from filter import run_primary_filter
from rss import fetch_rss_articles, filter_recent_articles, parse_pub_date, source_name
from url_resolver import needs_resolution, resolve_urls_async

use_utf8_console()

JST = timezone(timedelta(hours=9))
DEFAULT_SEED = 20261201

# 判定はチェックボックス3列で1行に1つだけ付ける。どれにも付いていない行を未判定として区別できる
# FALSE を入れておくと、スプレッドシートで列を選んで「挿入 > チェックボックス」とするだけで変換できる
SHEET_COLUMNS = ["ID", "媒体", "タイトル", "URL", "公開日時", "関係ある", "関係ない", "微妙", "備考"]
KEY_COLUMNS = [
    "id",
    "title",
    "source",
    "url",
    "resolved_url",
    "pub_date",
    "description",
    "primary_passed",
    "llm_judged",
    "llm_related",
    "llm_reason",
]


def format_jst(value: Optional[str]) -> str:
    parsed = parse_pub_date(value)
    if parsed is None:
        return value or ""
    return parsed.astimezone(JST).strftime("%Y-%m-%d %H:%M")


def dedupe_by_url(articles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """複数フィードで同じ記事が配信された場合に、同じ記事を2回判定させない。"""
    unique: Dict[str, Dict[str, Any]] = {}
    for article in articles:
        unique.setdefault(article["url"], article)
    return list(unique.values())


def load_known_articles(paths: List[str]) -> Tuple[Set[str], Set[str]]:
    """前の回の照合用CSVから、判定済みの記事のURLとタイトルを集める。"""
    urls, titles = set(), set()
    for path in paths:
        with open(path, encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                urls.add(row["url"])
                titles.add(row["title"])
    return urls, titles


def exclude_known(articles: List[Dict[str, Any]], urls: Set[str], titles: Set[str]) -> List[Dict[str, Any]]:
    """前の回と同じ記事を除く。同じ記事が別のURLで届くこともあるため、タイトルでも照合する。"""
    return [a for a in articles if a["url"] not in urls and a["title"] not in titles]


def build_rows(articles, primary_urls, judgments, resolved):
    """判定者用の行と、システム判定との照合用の行を、同じIDで作る。"""
    sheet_rows, key_rows = [], []
    for index, article in enumerate(articles, start=1):
        url = article["url"]
        llm_passed = judgments.get(url, {}).get("ai_filter_passed")
        source = source_name(article)

        sheet_rows.append({
            "ID": index,
            "媒体": source,
            "タイトル": article["title"],
            "URL": resolved.get(url, url),
            "公開日時": format_jst(article.get("pub_date")),
            "関係ある": "FALSE",
            "関係ない": "FALSE",
            "微妙": "FALSE",
            "備考": "",
        })
        key_rows.append({
            "id": index,
            "title": article["title"],
            "source": source,
            "url": url,
            "resolved_url": resolved.get(url, ""),
            "pub_date": article.get("pub_date") or "",
            "description": article.get("description") or "",
            "primary_passed": 1 if url in primary_urls else 0,
            "llm_judged": 0 if llm_passed is None else 1,
            "llm_related": "" if llm_passed is None else int(llm_passed),
            "llm_reason": (judgments[url].get("reason") or "") if llm_passed is not None else "",
        })
    return sheet_rows, key_rows


def main():
    parser = argparse.ArgumentParser(
        description="人手判定用の記事一覧CSV (判定者用) と、システム判定との照合用CSVを書き出す"
    )
    parser.add_argument("-o", "--output-prefix", help="出力ファイル名の接頭辞 (デフォルト: annotation_<取得日時>)")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help=f"並び順をシャッフルするシード (デフォルト: {DEFAULT_SEED})")
    parser.add_argument("--no-shuffle", action="store_true", help="RSSの取得順のまま書き出す")
    parser.add_argument("--no-resolve", action="store_true", help="Google系URLを元記事URLへ展開しない")
    parser.add_argument("--exclude", action="append", default=[], metavar="KEY_CSV", help="前の回の照合用CSV (_key.csv)。そこにある記事を除く (複数指定可)")
    args = parser.parse_args()

    fetched_at = datetime.now(JST)
    prefix = args.output_prefix or f"annotation_{fetched_at.strftime('%Y%m%d-%H%M')}"

    print("RSSフィードから記事を収集しています...")
    articles = fetch_rss_articles()
    fetched_count = len(articles)

    max_age_days = max_article_age_days()
    articles, stale_count = filter_recent_articles(articles, max_age_days)
    articles = dedupe_by_url(articles)
    print(f"取得 {fetched_count} 件 / 古い記事を除外 {stale_count} 件 / 重複除外後 {len(articles)} 件")
    known_count = 0
    if args.exclude:
        before = len(articles)
        articles = exclude_known(articles, *load_known_articles(args.exclude))
        known_count = before - len(articles)
        print(f"前の回と同じ記事を除外 {known_count} 件 / 残り {len(articles)} 件")

    if not articles:
        print("記事を取得できなかったため、ファイルは書き出しません。")
        sys.exit(1)

    primary_urls = {a["url"] for a in run_primary_filter(articles)}
    judgments = get_judgments_by_urls([a["url"] for a in articles])

    resolved: Dict[str, str] = {
        url: j["resolved_url"] for url, j in judgments.items() if j.get("resolved_url")
    }
    if not args.no_resolve:
        pending = [a["url"] for a in articles if needs_resolution(a["url"]) and a["url"] not in resolved]
        if pending:
            print(f"Google系URL ({len(pending)} 件) を元記事URLへ展開しています...")
            resolved.update(asyncio.run(resolve_urls_async(pending)))

    if not args.no_shuffle:
        random.Random(args.seed).shuffle(articles)

    sheet_rows, key_rows = build_rows(articles, primary_urls, judgments, resolved)

    sheet_path = f"{prefix}.csv"
    key_path = f"{prefix}_key.csv"
    meta_path = f"{prefix}_meta.json"
    write_csv(sheet_path, SHEET_COLUMNS, sheet_rows)
    write_csv(key_path, KEY_COLUMNS, key_rows)
    meta = {
        "fetched_at": fetched_at.isoformat(timespec="seconds"),
        "fetched_count": fetched_count,
        "stale_excluded": stale_count,
        "max_article_age_days": max_age_days,
        "exported_count": len(articles),
        "shuffled": not args.no_shuffle,
        "seed": None if args.no_shuffle else args.seed,
        "primary_passed": sum(r["primary_passed"] for r in key_rows),
        "llm_judged": sum(r["llm_judged"] for r in key_rows),
        "url_resolved": sum(1 for r in key_rows if r["resolved_url"]),
    }
    if args.exclude:
        meta["excluded_from"] = args.exclude
        meta["known_excluded"] = known_count
    atomic_write(meta_path, lambda f: json.dump(meta, f, ensure_ascii=False, indent=2))

    print(f"判定者用: {sheet_path} ({len(sheet_rows)} 件)")
    print(f"照合用  : {key_path}")
    print(f"メタ情報: {meta_path}")


if __name__ == "__main__":
    main()
