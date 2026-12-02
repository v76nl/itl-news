"""フィードの見直し用に、今のフィードと候補フィードの記事を集め、フィードごとにiTLと関係ある記事の量を比べる。

1. collect: 今のフィード (rss.RSS_URLS) と候補 (feed_candidates.txt) から直近の記事を集め、
   judge_ollama.py に渡す <接頭辞>_key.csv と、記事とフィードの対応 <接頭辞>_feeds.json を書き出す
2. judge_ollama.py <接頭辞>_key.csv --model <モデル> で判定する
3. report: フィードごとに、1日あたりの件数・関係ある割合・1日あたりの関係ある件数・今のフィードにない関係ある件数を出す
"""

import argparse
import csv
import json
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

import httpx
from bs4 import BeautifulSoup

from config import USER_AGENT
from console import use_utf8_console
from rss import RSS_URLS, parse_pub_date

use_utf8_console()

DEFAULT_CANDIDATES = "feed_candidates.txt"
DEFAULT_DAYS = 7
CURRENT_PREFIX = "現行: "
# 日付が1件しかないフィードは期間を測れないため、この日数に配信されたものとみなす
MIN_SPAN_DAYS = 1.0


def feed_label(url: str) -> str:
    """今のフィードの表示名。Googleニュースは検索語、それ以外はホストとパスで示す。"""
    parsed = urlparse(url)
    if parsed.hostname == "news.google.com":
        query = parse_qs(parsed.query).get("q", [""])[0]
        return f"Google検索「{query.replace(' when:2d', '')}」"
    return f"{parsed.hostname}{parsed.path}"


def load_candidates(path: str) -> Dict[str, str]:
    """「名前 | URL」の行を読む。空行と、行頭または空白の後の # から行末までは無視する (URL 内の # は残す)。"""
    feeds = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = re.sub(r"(^|\s)#.*$", "", line).strip()
            if not line:
                continue
            name, sep, url = line.partition("|")
            if not sep:
                raise ValueError(f"{path}: 「名前 | URL」の形ではありません: {line}")
            feeds[name.strip()] = url.strip()
    return feeds


def parse_feed_items(content: bytes) -> List[Tuple[str, str, Optional[datetime]]]:
    """RSS (item) と Atom (entry) の両方から (タイトル, URL, 公開日時) を取り出す。"""
    soup = BeautifulSoup(content, "xml")
    items = soup.find_all("item") or soup.find_all("entry")
    results = []
    for item in items:
        title = item.find("title")
        link = item.find("link")
        # Atom はリンクを href 属性に持つ
        href = (link.get("href") or link.text).strip() if link else ""
        date = item.find("pubDate") or item.find("dc:date") or item.find("date") or item.find("published") or item.find("updated")
        if title and href:
            results.append((title.text.strip(), href, parse_pub_date(date.text.strip()) if date else None))
    return results


def collect(feeds: Dict[str, str], days: float, client: httpx.Client) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    """フィードごとに直近 days 日の記事を集める。同じURLは1件にまとめ、どのフィードで届いたかを記録する。"""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    articles: Dict[str, Dict[str, Any]] = {}
    stats: Dict[str, Dict[str, Any]] = {}
    for name, url in feeds.items():
        try:
            response = client.get(url)
            response.raise_for_status()
            items = parse_feed_items(response.content)
        except Exception as e:
            print(f"取得できませんでした ({name}): {e}")
            stats[name] = {"url": url, "items": 0, "span_days": days, "error": str(e)}
            continue

        recent = [(t, u, p) for t, u, p in items if p is None or p >= cutoff]
        dates = [p for _, _, p in recent if p]
        span = (max(dates) - min(dates)).total_seconds() / 86400 if len(dates) >= 2 else 0.0
        stats[name] = {"url": url, "items": len(recent), "span_days": max(span, MIN_SPAN_DAYS)}
        for title, href, _ in recent:
            entry = articles.setdefault(href, {"title": title, "feeds": []})
            if name not in entry["feeds"]:
                entry["feeds"].append(name)
        print(f"{name}: {len(recent)} 件 (期間 {stats[name]['span_days']:.1f} 日)")
    return articles, stats


def normalize_title(title: str) -> str:
    """Googleニュースの「 - 媒体名」と空白を除き、同じ記事が別のURLで届いたものを同じとみなせるようにする。"""
    text = unicodedata.normalize("NFKC", title).rsplit(" - ", 1)[0]
    return "".join(text.split())


def summarize(data: Dict[str, Any], probs: Dict[str, float], threshold: float = 0.5) -> List[Dict[str, Any]]:
    current = {name for name in data["stats"] if name.startswith(CURRENT_PREFIX)}
    current_titles = {normalize_title(a["title"]) for a in data["articles"] if set(a["feeds"]) & current}

    rows = []
    for name, st in data["stats"].items():
        judged = [a for a in data["articles"] if name in a["feeds"] and str(a["id"]) in probs]
        related = [a for a in judged if probs[str(a["id"])] >= threshold]
        is_current = name in current
        new_related = [] if is_current else [a for a in related if normalize_title(a["title"]) not in current_titles]
        span = st["span_days"]
        rows.append({
            "feed": name,
            "items": len(judged),
            "per_day": len(judged) / span,
            "related_rate": len(related) / len(judged) if judged else None,
            "related_per_day": len(related) / span,
            "new_related_per_day": None if is_current else len(new_related) / span,
        })
    return sorted(rows, key=lambda r: -r["related_per_day"])


def display_width(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def print_report(rows: List[Dict[str, Any]]) -> None:
    name_width = max(display_width(r["feed"]) for r in rows) + 2
    headers = ["件数", "件/日", "関係ある率", "関係ある/日", "うち新規/日"]
    print("フィード" + " " * (name_width - 8) + "".join(" " * (12 - display_width(h)) + h for h in headers))
    for r in rows:
        rate = "-" if r["related_rate"] is None else f"{r['related_rate']:.0%}"
        new = "-" if r["new_related_per_day"] is None else f"{r['new_related_per_day']:.1f}"
        cells = [str(r["items"]), f"{r['per_day']:.1f}", rate, f"{r['related_per_day']:.1f}", new]
        print(r["feed"] + " " * (name_width - display_width(r["feed"])) + "".join(c.rjust(12) for c in cells))
    print("\nうち新規/日: 今のフィードでは届いていない (タイトルで照合) 関係ある記事の1日あたりの件数")


def main():
    parser = argparse.ArgumentParser(description="今のフィードと候補フィードを、iTLと関係ある記事の量で比べる")
    sub = parser.add_subparsers(dest="command", required=True)

    p_collect = sub.add_parser("collect", help="記事を集め、判定用の _key.csv と _feeds.json を書き出す")
    p_collect.add_argument("prefix", help="出力ファイルの接頭辞 (例: feed_survey_20261202)")
    p_collect.add_argument("--candidates", default=DEFAULT_CANDIDATES, help=f"候補フィードの一覧 (デフォルト: {DEFAULT_CANDIDATES})")
    p_collect.add_argument("--days", type=float, default=DEFAULT_DAYS, help=f"直近何日の記事を集めるか (デフォルト: {DEFAULT_DAYS})")

    p_report = sub.add_parser("report", help="judge_ollama.py の判定結果をフィードごとに集計する")
    p_report.add_argument("prefix", help="collect で指定した接頭辞")
    p_report.add_argument("--model", required=True, help="judge_ollama.py で使ったモデル名 (例: gemma4:26b-a4b)")
    p_report.add_argument("--threshold", type=float, default=0.5, help="この確率以上を「関係ある」とみなす (デフォルト: 0.5)")
    args = parser.parse_args()

    if args.command == "collect":
        feeds = {f"{CURRENT_PREFIX}{feed_label(url)}": url for url in RSS_URLS}
        feeds.update(load_candidates(args.candidates))
        with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=15.0, follow_redirects=True) as client:
            articles, stats = collect(feeds, args.days, client)
        listed = [{"id": i, "url": url, **a} for i, (url, a) in enumerate(articles.items(), start=1)]
        with open(f"{args.prefix}_key.csv", "w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["id", "title", "url"])
            writer.writerows([a["id"], a["title"], a["url"]] for a in listed)
        with open(f"{args.prefix}_feeds.json", "w", encoding="utf-8") as f:
            json.dump({"collected_at": datetime.now(timezone.utc).isoformat(), "stats": stats, "articles": listed}, f, ensure_ascii=False, indent=1)
        print(f"\n重複を除いて {len(listed)} 件 -> {args.prefix}_key.csv")
        print(f"次に: uv run src/judge_ollama.py {args.prefix}_key.csv --model <モデル>")
        return

    with open(f"{args.prefix}_feeds.json", encoding="utf-8") as f:
        data = json.load(f)
    pred_path = f"{args.prefix}_ollama_{args.model.replace(':', '-')}.csv"
    with open(pred_path, encoding="utf-8", newline="") as f:
        probs = {r["id"]: float(r["p_related"]) for r in csv.DictReader(f) if r["p_related"]}
    print(f"集めた日時: {data.get('collected_at', '-')} / 判定: {args.model} / しきい値 {args.threshold:g}\n")
    print_report(summarize(data, probs, args.threshold))


if __name__ == "__main__":
    main()
