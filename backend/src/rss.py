import re
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import List, Dict, Any, Optional, Tuple
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

from config import USER_AGENT


# 取得対象とするRSSフィードのURLリスト
RSS_URLS = [
    # --- 【超大量取得】Googleニュース（検索クエリ拡張） ---
    # 「情報 OR IT OR セキュリティ OR AI」の検索結果をRSS化（1フィードで〜100件取得可能）
    "https://news.google.com/rss/search?q=%E6%83%85%E5%A0%B1+OR+IT+OR+%E3%82%BB%E3%82%AD%E3%83%A5%E3%83%AA%E3%83%86%E3%82%A3+OR+AI&hl=ja&gl=JP&ceid=JP:ja",
    
    # --- 【大量取得】プレスリリース・企業動向 ---
    "https://prtimes.jp/index.rdf",                         # PR TIMES 新着 (カテゴリ別のRSSは提供終了)
    
    # --- ポータルサイト：既存フィード（速報・トピックス補完用） ---
    "https://news.yahoo.co.jp/rss/topics/it.xml",           # Yahoo IT
    "https://news.yahoo.co.jp/rss/topics/top-picks.xml",    # Yahoo 主要
    "https://news.yahoo.co.jp/rss/topics/science.xml",     # Yahoo 科学
    "https://news.livedoor.com/rss/summary/25.xml",         # Livedoor IT (52は映画)
    
    # --- 総合IT・テクノロジー専門メディア（新着全件配信系） ---
    "https://rss.itmedia.co.jp/rss/2.0/news_bursts.xml",    # ITmedia 総合新着
    "https://ascii.jp/rss.xml",                             # ASCII.jp 総合新着
    "https://gigazine.net/news/rss_2.0/",                   # GIGAZINE 最新記事
    
    # --- ビジネス・エンタープライズ・アプリケーション系 ---
    "https://feeds.japan.zdnet.com/rss/zdnet/all.rdf",    # ZDNET Japan 新着
    "https://webtan.impress.co.jp/rss.xml",               # Web担当者Forum
    "https://forest.watch.impress.co.jp/data/rss/1.0/wf/feed.rdf",  # 窓の杜

    # --- 新聞・公共放送メディア ---
    "https://news.web.nhk/n-data/conf/na/rss/cat0.xml",   # NHKニュース 主要
    "https://news.web.nhk/n-data/conf/na/rss/cat5.xml",   # NHKニュース 経済
]

# 記事URLのホストから媒体名を引く表。フィードのURLと記事のURLはホストが違うことがあるため、記事側のホストで持つ
SOURCE_NAME_BY_HOST = {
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


def source_name(article: Dict[str, Any]) -> str:
    """Googleニュース経由はタイトル末尾の「 - 媒体名」から、それ以外はURLのホストから媒体名を決める。"""
    host = urlparse(article["url"]).hostname or ""
    if host == "news.google.com" and " - " in article["title"]:
        return article["title"].rsplit(" - ", 1)[1].strip()
    return SOURCE_NAME_BY_HOST.get(host, host)

# 要約として残す文字数の上限。冒頭に要点が書かれるため、先頭だけで足りる (Web担当者Forum は本文全体を配信している)
MAX_DESCRIPTION_CHARS = 300
# Googleニュースの description はタイトルと媒体名のリンクだけで、要約を含まない
HOSTS_WITHOUT_SUMMARY = {"news.google.com"}
# PR TIMES の description に入る画像・表の参照 (例:「[画像1: https://...]」「[表1: https://...]」)。description は約170文字で切られるため、閉じ括弧がないまま終わるものも除く
_IMAGE_REFERENCE = re.compile(r"\[(?:画像|表)\d*:[^\]]*(?:\]|$)")
_WHITESPACE = re.compile(r"\s+")


def clean_description(raw: Optional[str], url: str) -> Optional[str]:
    """RSS の description からHTMLや画像の参照を除き、先頭 MAX_DESCRIPTION_CHARS 文字の要約にする。要約がなければ None。"""
    if not raw or (urlparse(url).hostname or "") in HOSTS_WITHOUT_SUMMARY:
        return None
    html = BeautifulSoup(raw, "html.parser")
    # Web担当者Forum はタイトル・著者・共有ボタンなども含むため、本文の部分だけを使う
    body = html.select_one(".field--name-body") or html
    text = _IMAGE_REFERENCE.sub(" ", body.get_text(" ", strip=True))
    text = _WHITESPACE.sub(" ", text).strip()
    return text[:MAX_DESCRIPTION_CHARS] or None


def fetch_rss_articles() -> List[Dict[str, Any]]:
    """指定されたすべてのRSSフィードから記事を取得して解析する。"""
    articles = []
    
    with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=10.0) as client:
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
                    # RSS 1.0 (RDF) のフィードは公開日時を dc:date に持つ
                    pub_date = item.find("pubDate") or item.find("dc:date") or item.find("date")
                    description = item.find("description")

                    if title and link:
                        article_url = link.text.strip()
                        articles.append({
                            "title": title.text.strip(),
                            "url": article_url,
                            "pub_date": pub_date.text.strip() if pub_date else None,
                            "description": clean_description(description.text if description else None, article_url),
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