import argparse
import asyncio
import csv
import json
import os
import random
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

# Windowsでのエンコーディングエラー対策
if sys.platform.startswith('win'):
    try:
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    except AttributeError:
        pass

from database import DB_PATH
from filter import run_primary_filter
from rss import fetch_rss_articles, filter_recent_articles, parse_pub_date
from url_resolver import needs_resolution, resolve_urls_async

JST = timezone(timedelta(hours=9))
DEFAULT_MAX_ARTICLE_AGE_DAYS = 7
DEFAULT_SEED = 20261201

SOURCE_BY_HOST = {
    "news.yahoo.co.jp": "Yahoo!ニュース",
    "news.livedoor.com": "ライブドアニュース",
    "www.itmedia.co.jp": "ITmedia",
    "ascii.jp": "ASCII.jp",
    "gigazine.net": "GIGAZINE",
    "japan.zdnet.com": "ZDNET Japan",
    "webtan.impress.co.jp": "Web担当者Forum",
    "forest.watch.impress.co.jp": "窓の杜",
    "prtimes.jp": "PR TIMES",
    "news.web.nhk": "NHKニュース",
    "www3.nhk.or.jp": "NHKニュース",
}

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
    "primary_passed",
    "llm_judged",
    "llm_related",
    "llm_reason",
]


def source_name(article: Dict[str, Any]) -> str:
    """Googleニュース経由はタイトル末尾の「 - 媒体名」から、それ以外はURLのホストから媒体名を決める。"""
    host = urlparse(article["url"]).hostname or ""
    if host == "news.google.com" and " - " in article["title"]:
        return article["title"].rsplit(" - ", 1)[1].strip()
    return SOURCE_BY_HOST.get(host, host)


def format_jst(value: Optional[str]) -> str:
    parsed = parse_pub_date(value)
    if parsed is None:
        return value or ""
    return parsed.astimezone(JST).strftime("%Y-%m-%d %H:%M")


def load_db_judgments(urls: List[str]) -> Dict[str, Dict[str, Any]]:
    """既存DBにある判定結果をURLで引く。DBがなければ空を返し、新規作成はしない。"""
    if not os.path.exists(DB_PATH):
        return {}
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(articles)")}
        resolved_col = "resolved_url" if "resolved_url" in columns else "NULL AS resolved_url"
        judgments = {}
        for i in range(0, len(urls), 500):
            chunk = urls[i:i + 500]
            placeholders = ",".join("?" * len(chunk))
            rows = conn.execute(
                f"SELECT url, {resolved_col}, ai_filter_passed, reason FROM articles WHERE url IN ({placeholders})",
                chunk,
            )
            for row in rows:
                judgments[row["url"]] = dict(row)
        return judgments
    finally:
        conn.close()


def write_csv(path: str, columns: List[str], rows: List[Dict[str, Any]]):
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(
        description="人手判定用の記事一覧CSV (判定者用) と、システム判定との照合用CSVを書き出す"
    )
    parser.add_argument("-o", "--output-prefix", help="出力ファイル名の接頭辞 (デフォルト: annotation_<取得日時>)")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help=f"並び順をシャッフルするシード (デフォルト: {DEFAULT_SEED})")
    parser.add_argument("--no-shuffle", action="store_true", help="RSSの取得順のまま書き出す")
    parser.add_argument("--no-resolve", action="store_true", help="Google系URLを元記事URLへ展開しない")
    args = parser.parse_args()

    fetched_at = datetime.now(JST)
    prefix = args.output_prefix or f"annotation_{fetched_at.strftime('%Y%m%d-%H%M')}"

    print("RSSフィードから記事を収集しています...")
    articles = fetch_rss_articles()
    fetched_count = len(articles)

    max_age_days = float(os.environ.get("MAX_ARTICLE_AGE_DAYS", str(DEFAULT_MAX_ARTICLE_AGE_DAYS)))
    articles, stale_count = filter_recent_articles(articles, max_age_days)

    # 複数フィードで同じ記事が配信された場合に、同じ記事を2回判定させない
    unique: Dict[str, Dict[str, Any]] = {}
    for article in articles:
        unique.setdefault(article["url"], article)
    articles = list(unique.values())
    print(f"取得 {fetched_count} 件 / 古い記事を除外 {stale_count} 件 / 重複除外後 {len(articles)} 件")

    if not articles:
        print("記事を取得できなかったため、ファイルは書き出しません。")
        sys.exit(1)

    primary_urls = {a["url"] for a in run_primary_filter(articles)}
    judgments = load_db_judgments([a["url"] for a in articles])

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

    sheet_rows, key_rows = [], []
    for index, article in enumerate(articles, start=1):
        url = article["url"]
        judgment = judgments.get(url, {})
        llm_passed = judgment.get("ai_filter_passed")
        source = source_name(article)
        display_url = resolved.get(url, url)

        sheet_rows.append({
            "ID": index,
            "媒体": source,
            "タイトル": article["title"],
            "URL": display_url,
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
            "primary_passed": 1 if url in primary_urls else 0,
            "llm_judged": 0 if llm_passed is None else 1,
            "llm_related": "" if llm_passed is None else int(llm_passed),
            "llm_reason": (judgment.get("reason") or "") if llm_passed is not None else "",
        })

    sheet_path = f"{prefix}.csv"
    key_path = f"{prefix}_key.csv"
    meta_path = f"{prefix}_meta.json"
    write_csv(sheet_path, SHEET_COLUMNS, sheet_rows)
    write_csv(key_path, KEY_COLUMNS, key_rows)
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump({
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
        }, f, ensure_ascii=False, indent=2)

    print(f"判定者用: {sheet_path} ({len(sheet_rows)} 件)")
    print(f"照合用  : {key_path}")
    print(f"メタ情報: {meta_path}")


if __name__ == "__main__":
    main()
