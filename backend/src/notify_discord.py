"""その日に新しく選ばれた記事を、Discord の Webhook に投稿する。

部のPCで毎日 main.py のあとに動かす (daily_run.sh)。投稿先は環境変数 DISCORD_WEBHOOK_URL で、
設定がなければ何もしない。Webhook のURLは、知っている人なら誰でも投稿できる秘密の値なので、
エラーの表示にも出さない。

使い方:
    uv run src/notify_discord.py          # 未投稿の記事を投稿し、投稿済みとして記録する
    uv run src/notify_discord.py --test   # 最近の記事で見た目だけ確かめる (投稿済みにはしない)
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
from dotenv import load_dotenv

from console import use_utf8_console
from database import get_related_articles_for_discord, initialize_database, mark_discord_posted
from news_card import find_fonts, render_card
from rss import parse_pub_date

# 読むのは学部の学生なので、日時は日本時間で出す (部のPCの設定によらないよう固定する)
JST = timezone(timedelta(hours=9))
WEEKDAYS_JA = "月火水木金土日"
ACCENT_COLOR = 0xE83421
# 1回の投稿に並べる記事の数。残りは件数だけ出し、一覧ページに誘導する
MAX_LISTED = 10
# 前回の実行に失敗していても拾えるよう、1日より少し長くとる
RECENT_HOURS = 48
# Discord の埋め込みの本文の上限 (文字数)
DESCRIPTION_LIMIT = 4096
REQUEST_TIMEOUT_SECONDS = 30.0
CARD_FILENAME = "itl-news.png"
# 見出しの2文字ずつの組がこの割合以上重なっていれば、同じニュースとみなす。
# 12/6 の記事で、同じニュースの言い換えは 0.5 以上、別のニュースは 1組を除き 0.5 未満だった
SIMILAR_THRESHOLD = 0.5
MIN_BIGRAMS = 8
# Discord のマークダウンで意味を持つ文字。見出しにあっても、そのまま表示されるようにする
MARKDOWN_CHARS = "\\[]()*_~`|>#"


def escape_markdown(text: str) -> str:
    return "".join(f"\\{c}" if c in MARKDOWN_CHARS else c for c in text)


def with_from(page_url: str, source: str) -> str:
    """どこから一覧に来たかをアクセス解析で数えられるよう、URL に ?from= を付ける。"""
    parts = urlsplit(page_url)
    query = dict(parse_qsl(parts.query))
    query["from"] = source
    return urlunsplit(parts._replace(query=urlencode(query)))


def _bigrams(text: str) -> Set[str]:
    chars = re.sub(r"[\W_]", "", text.lower())
    return {chars[i:i + 2] for i in range(len(chars) - 1)}


def is_similar(a: str, b: str) -> bool:
    """2つの見出しが同じニュースを別の言い方で書いたものらしいか (2文字ずつの組の重なりで見る)。"""
    a_grams, b_grams = _bigrams(a), _bigrams(b)
    # 短い見出しでは、重なりの割合が当てにならないため、同じときだけ同じとみなす
    if min(len(a_grams), len(b_grams)) < MIN_BIGRAMS:
        return a == b
    return len(a_grams & b_grams) / min(len(a_grams), len(b_grams)) >= SIMILAR_THRESHOLD


def pick_articles(articles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """おすすめ度の高い順に並べ、先に選んだ記事と見出しの似た記事を除く。

    スコアが同じなら公開日時の新しい順にし、スコアのない記事と日時の読めない記事は後ろに回す。
    """
    oldest = datetime.min.replace(tzinfo=timezone.utc)
    candidates = [{**article, "published": parse_pub_date(article["pub_date"])} for article in articles]
    candidates.sort(key=lambda a: a["published"] or oldest, reverse=True)
    candidates.sort(key=lambda a: a.get("recommend_score") if a.get("recommend_score") is not None else float("-inf"), reverse=True)
    picked: List[Dict[str, Any]] = []
    for article in candidates:
        if not any(is_similar(article["headline"], other["headline"]) for other in picked):
            picked.append(article)
    return picked


def build_payload(articles: List[Dict[str, Any]], now: datetime, page_url: Optional[str], title_prefix: str = "") -> Dict[str, Any]:
    picked = pick_articles(articles)
    lines = []
    for article in picked[:MAX_LISTED]:
        time = article["published"].astimezone(JST).strftime("%H:%M") if article["published"] else ""
        meta = " ・ ".join(text for text in (article["source"], time) if text)
        lines.append(f"**[{escape_markdown(article['headline'])}]({article['url']})**\n{escape_markdown(meta)}")

    rest = len(picked) - min(len(picked), MAX_LISTED)
    footer = ""
    if rest > 0:
        footer = f"ほか {rest} 件は[一覧]({page_url})で" if page_url else f"ほか {rest} 件"
    elif page_url:
        footer = f"[一覧で見る]({page_url})"

    # 本文が上限を超えるときは、後ろの記事から削る
    while lines and len("\n\n".join(lines + [footer])) > DESCRIPTION_LIMIT:
        lines.pop()

    local_now = now.astimezone(JST)
    embed: Dict[str, Any] = {
        "title": f"{title_prefix}{local_now.month}月{local_now.day}日 ({WEEKDAYS_JA[local_now.weekday()]}) の iTL ニュース",
        "description": "\n\n".join(line for line in lines + [footer] if line),
        "color": ACCENT_COLOR,
    }
    if page_url:
        embed["url"] = page_url
    # 見出しに @everyone などがあっても、通知が飛ばないようにする
    return {"username": "iTL News", "embeds": [embed], "allowed_mentions": {"parse": []}}


def attach_card(payload: Dict[str, Any], image: bytes) -> Dict[str, Any]:
    """まとめの画像を、埋め込みの下に大きく出す。"""
    embed = {**payload["embeds"][0], "image": {"url": f"attachment://{CARD_FILENAME}"}}
    return {**payload, "embeds": [embed]}


def post(client: httpx.Client, webhook_url: str, payload: Dict[str, Any], image: Optional[bytes] = None) -> None:
    if image is None:
        response = client.post(webhook_url, json=payload)
    else:
        response = client.post(
            webhook_url,
            data={"payload_json": json.dumps(attach_card(payload, image), ensure_ascii=False)},
            files={"files[0]": (CARD_FILENAME, image, "image/png")},
        )
    response.raise_for_status()


def make_card(articles: List[Dict[str, Any]], now: datetime) -> Optional[bytes]:
    """まとめの画像を作る。作れないとき (日本語フォントがないなど) は None を返し、文字だけで投稿する。"""
    fonts = find_fonts()
    if fonts is None:
        print("日本語フォントが見つからないため、画像は付けずに投稿します。")
        return None
    try:
        return render_card(pick_articles(articles), now, fonts)
    except (OSError, ValueError) as e:
        print(f"画像を作れなかったため、画像は付けずに投稿します ({type(e).__name__})。")
        return None


def main(argv: Optional[List[str]] = None, client: Optional[httpx.Client] = None) -> int:
    use_utf8_console()
    parser = argparse.ArgumentParser(description="新しく選ばれた記事を Discord に投稿する")
    parser.add_argument("--test", action="store_true", help="最近の記事で見た目だけ確かめる (投稿済みにはしない)")
    args = parser.parse_args(argv)

    load_dotenv()
    webhook_url = os.environ.get("DISCORD_WEBHOOK_URL")
    if not webhook_url:
        print("DISCORD_WEBHOOK_URL が設定されていないため、Discord には投稿しません。")
        return 0
    page_url = os.environ.get("NEWS_PAGE_URL")
    if page_url:
        page_url = with_from(page_url, "discord")

    initialize_database()
    # --test では、すでに投稿した記事や古い記事も含めて組み立てる
    if args.test:
        articles = get_related_articles_for_discord(within_hours=None, unposted_only=False)
    else:
        articles = get_related_articles_for_discord(within_hours=RECENT_HOURS)
    if not articles:
        print("新しく選ばれた記事がないため、Discord には投稿しません。")
        return 0

    now = datetime.now(timezone.utc)
    payload = build_payload(articles, now, page_url, title_prefix="(テスト) " if args.test else "")
    image = make_card(articles, now)
    try:
        with client or httpx.Client(timeout=REQUEST_TIMEOUT_SECONDS) as http:
            post(http, webhook_url, payload, image)
    except httpx.HTTPStatusError as e:
        # 例外の文面には Webhook のURL (秘密の値) が入るため、状態コードだけを出す
        print(f"Discord への投稿に失敗しました (HTTP {e.response.status_code})。")
        return 1
    except httpx.HTTPError as e:
        print(f"Discord への投稿に失敗しました ({type(e).__name__})。")
        return 1

    if not args.test:
        mark_discord_posted([a["rss_url"] for a in articles])
    total = len(pick_articles(articles))
    listed = min(total, MAX_LISTED)
    print(f"Discord に投稿しました。{total} 件のうち {listed} 件を並べ、残りは件数だけ出しました。" if total > listed else f"Discord に {total} 件の記事を投稿しました。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
