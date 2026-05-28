import httpx
from bs4 import BeautifulSoup
from typing import List, Dict, Any

# 取得対象とするRSSフィードのURLリスト
RSS_URLS = [
    "https://news.yahoo.co.jp/rss/topics/it.xml",
    "https://news.livedoor.com/rss/summary/52.xml"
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