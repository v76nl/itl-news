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
    # iTLの学びのうち、IT系の媒体からは届きにくい法・政策・国際関係の記事を補う。
    # 検索結果は関連度順で古い記事も混ざるため、when:2d で直近2日に絞る
    # 「著作権 OR 個人情報 OR 不正アクセス OR サイバー犯罪 OR 誹謗中傷 when:2d」
    "https://news.google.com/rss/search?q=%E8%91%97%E4%BD%9C%E6%A8%A9+OR+%E5%80%8B%E4%BA%BA%E6%83%85%E5%A0%B1+OR+%E4%B8%8D%E6%AD%A3%E3%82%A2%E3%82%AF%E3%82%BB%E3%82%B9+OR+%E3%82%B5%E3%82%A4%E3%83%90%E3%83%BC%E7%8A%AF%E7%BD%AA+OR+%E8%AA%B9%E8%AC%97%E4%B8%AD%E5%82%B7+when%3A2d&hl=ja&gl=JP&ceid=JP:ja",
    # 「デジタル庁 OR AI規制 OR AI法 OR スマホ新法 OR 電気通信事業法 OR 情報流通プラットフォーム when:2d」
    "https://news.google.com/rss/search?q=%E3%83%87%E3%82%B8%E3%82%BF%E3%83%AB%E5%BA%81+OR+AI%E8%A6%8F%E5%88%B6+OR+AI%E6%B3%95+OR+%E3%82%B9%E3%83%9E%E3%83%9B%E6%96%B0%E6%B3%95+OR+%E9%9B%BB%E6%B0%97%E9%80%9A%E4%BF%A1%E4%BA%8B%E6%A5%AD%E6%B3%95+OR+%E6%83%85%E5%A0%B1%E6%B5%81%E9%80%9A%E3%83%97%E3%83%A9%E3%83%83%E3%83%88%E3%83%95%E3%82%A9%E3%83%BC%E3%83%A0+when%3A2d&hl=ja&gl=JP&ceid=JP:ja",
    # 「偽情報 OR フェイクニュース OR 経済安全保障 OR 輸出規制 OR サイバー攻撃 when:2d」
    "https://news.google.com/rss/search?q=%E5%81%BD%E6%83%85%E5%A0%B1+OR+%E3%83%95%E3%82%A7%E3%82%A4%E3%82%AF%E3%83%8B%E3%83%A5%E3%83%BC%E3%82%B9+OR+%E7%B5%8C%E6%B8%88%E5%AE%89%E5%85%A8%E4%BF%9D%E9%9A%9C+OR+%E8%BC%B8%E5%87%BA%E8%A6%8F%E5%88%B6+OR+%E3%82%B5%E3%82%A4%E3%83%90%E3%83%BC%E6%94%BB%E6%92%83+when%3A2d&hl=ja&gl=JP&ceid=JP:ja",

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
    "https://xtech.nikkei.com/rss/index.rdf",               # 日経クロステック 新着
    "https://feeds.japan.cnet.com/rss/cnet/all.rdf",        # CNET Japan 総合
    "https://www.security-next.com/feed",                   # Security NEXT (セキュリティ事故・脆弱性)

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
    "xtech.nikkei.com": "日経クロステック",
    "japan.cnet.com": "CNET Japan",
    "www.security-next.com": "Security NEXT",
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