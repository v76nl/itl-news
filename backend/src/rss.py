from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import List, Dict, Any, Optional, Tuple

import httpx
from bs4 import BeautifulSoup


# 取得対象とするRSSフィードのURLリスト
RSS_URLS = [
    # --- 【超大量取得】Googleニュース（検索クエリ拡張） ---
    # 「情報 OR IT OR セキュリティ OR AI」の検索結果をRSS化（1フィードで〜100件取得可能）
    "https://news.google.com/rss/search?q=%E6%83%85%E5%A0%B1+OR+IT+OR+%E3%82%BB%E3%82%AD%E3%83%A5%E3%83%AA%E3%83%86%E3%82%A3+OR+AI&hl=ja&gl=JP&ceid=JP:ja",
    
    # --- 【大量取得】プレスリリース・企業動向 ---
    "https://prtimes.jp/main/html/rd/index.php?sub_category_id=1&mode=rss",  # PR TIMES コンピュータ・ソフトウェア
    "https://prtimes.jp/main/html/rd/index.php?sub_category_id=2&mode=rss",  # PR TIMES ネットサービス
    "https://prtimes.jp/main/html/rd/index.php?sub_category_id=3&mode=rss",  # PR TIMES IT・ガジェット
    
    # --- ポータルサイト：既存フィード（速報・トピックス補完用） ---
    "https://news.yahoo.co.jp/rss/topics/it.xml",           # Yahoo IT
    "https://news.yahoo.co.jp/rss/topics/top-picks.xml",    # Yahoo 主要
    "https://news.yahoo.co.jp/rss/topics/science.xml",     # Yahoo 科学
    "https://news.livedoor.com/rss/summary/52.xml",         # Livedoor IT・科学
    
    # --- 総合IT・テクノロジー専門メディア（新着全件配信系） ---
    "https://rss.itmedia.co.jp/rss/2.0/news_bursts.xml",    # ITmedia 総合新着
    "https://ascii.jp/rss.xml",                             # ASCII.jp 総合新着
    "https://gigazine.net/news/rss_2.0/",                   # GIGAZINE 最新記事
    
    # --- ビジネス・エンタープライズ・アプリケーション系 ---
    "https://japan.zdnet.com/info/feed/",                 # ZDNET Japan 新着
    "https://webtan.impress.co.jp/rss.xml",               # Web担当者Forum
    "https://forest.watch.impress.co.jp/rss.xml",         # 窓の杜

    # --- 新聞・公共放送メディア ---
    "https://news.web.nhk/n-data/conf/na/rss/cat0.xml",   # NHKニュース 主要
    "https://news.web.nhk/n-data/conf/na/rss/cat5.xml",   # NHKニュース 経済
]

def fetch_rss_articles() -> List[Dict[str, Any]]:
    """指定されたすべてのRSSフィードから記事を取得して解析する。"""
    articles = []
    
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    }
    
    with httpx.Client(headers=headers, timeout=10.0) as client:
        for url in RSS_URLS:
            try:
                response = client.get(url)
                if response.status_code != 200:
                    continue
                
                # XMLとしてパースを実行
                soup = BeautifulSoup(response.content, "xml")
                items = soup.find_all("item")
                
                for item in items:
                    title = item.find("title")
                    link = item.find("link")
                    pub_date = item.find("pubDate")
                    
                    if title and link:
                        articles.append({
                            "title": title.text.strip(),
                            "url": link.text.strip(),
                            "pub_date": pub_date.text.strip() if pub_date else None
                        })
            except Exception as e:
                print(f"RSS取得エラー ({url}): {e}")

    return articles


def parse_pub_date(value: Optional[str]) -> Optional[datetime]:
    """RFC 822 または ISO 8601 形式の公開日時を、タイムゾーン付きの datetime に変換する。"""
    if not value:
        return None
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def filter_recent_articles(
    articles: List[Dict[str, Any]], max_age_days: float
) -> Tuple[List[Dict[str, Any]], int]:
    """公開日時が max_age_days 日より古い記事を除外する。日時が読めない記事は判断できないため残す。"""
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)
    recent = []
    for article in articles:
        published = parse_pub_date(article.get("pub_date"))
        if published is None or published >= cutoff:
            recent.append(article)
    return recent, len(articles) - len(recent)