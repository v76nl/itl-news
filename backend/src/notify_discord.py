"""その日に新しく選ばれた記事を、Discord の Webhook に投稿する。

部のPCで毎日 main.py のあとに動かす (daily_run.sh)。投稿先は環境変数 DISCORD_WEBHOOK_URL で、
複数のサーバーに流すときはカンマか空白で区切って並べる。設定がなければ何もしない。Webhook のURLは、知っている人なら誰でも投稿できる秘密の値なので、
エラーの表示にも出さない。

使い方:
    uv run src/notify_discord.py          # 未投稿の記事を投稿し、投稿済みとして記録する
    uv run src/notify_discord.py --test   # 最近の記事で見た目だけ確かめる (投稿済みにはしない)
"""

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import httpx
from dotenv import load_dotenv

from console import use_utf8_console
from database import get_related_articles_for_discord, initialize_database, mark_discord_posted
from jst import format_date, format_meta
from news_card import find_fonts, render_card
from database import get_same_event_verdicts
from selection import DISCORD_RECENT_HOURS, MAX_LISTED, pick_articles, same_event_from

# 埋め込みの左の帯の色。iTL の赤は警告のように強く見えるため、一覧の画面の文字と同じ黒にする (0 は色なしとみなされるため #111111)
EMBED_COLOR = 0x111111
# Discord の埋め込みの本文の上限 (文字数)
DESCRIPTION_LIMIT = 4096
REQUEST_TIMEOUT_SECONDS = 30.0
CARD_FILENAME = "itl-news.png"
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


def resolve_avatar_url(raw_page_url: Optional[str]) -> Optional[str]:
    """Discord Webhook 投稿に添えるアイコン画像の URL を返す。"""
    explicit = os.environ.get("DISCORD_AVATAR_URL", "").strip()
    if explicit:
        return explicit
    if not raw_page_url:
        return None
    parts = urlsplit(raw_page_url.strip())
    if not (parts.scheme and parts.netloc):
        return None
    path = parts.path or "/"
    if not path.endswith("/") and not path.endswith(".html"):
        path = f"{path}/"
    base = urlunsplit((parts.scheme, parts.netloc, path, "", ""))
    return urljoin(base, "icon-512.png")


def build_payload(
    picked: List[Dict[str, Any]],
    now: datetime,
    page_url: Optional[str],
    title_prefix: str = "",
    version: Optional[str] = None,
    avatar_url: Optional[str] = None,
) -> Dict[str, Any]:
    """pick_articles で選んで並べた記事から、投稿の中身を作る。version は埋め込みの最下部に小さく出す。"""
    lines = []
    for article in picked[:MAX_LISTED]:
        meta = format_meta(article["source"], article["published"])
        lines.append(f"**[{escape_markdown(article['headline'])}]({article['url']})**\n{escape_markdown(meta)}")

    rest = len(picked) - min(len(picked), MAX_LISTED)
    footer = ""
    if rest > 0:
        footer = f"ほか {rest} 件は一覧で\n{page_url}" if page_url else f"ほか {rest} 件"
    elif page_url:
        footer = f"一覧で見る\n{page_url}"

    # 本文が上限を超えるときは、後ろの記事から削る
    while lines and len("\n\n".join(lines + [footer])) > DESCRIPTION_LIMIT:
        lines.pop()

    embed: Dict[str, Any] = {
        "title": f"{title_prefix}{format_date(now)} の iTL ニュース",
        "description": "\n\n".join(line for line in lines + [footer] if line),
        "color": EMBED_COLOR,
    }
    if page_url:
        embed["url"] = page_url
    if version:
        embed["footer"] = {"text": version}
    # 見出しに @everyone などがあっても、通知が飛ばないようにする
    payload: Dict[str, Any] = {"username": "iTL News", "embeds": [embed], "allowed_mentions": {"parse": []}}
    if avatar_url:
        payload["avatar_url"] = avatar_url
    return payload


def code_version() -> Optional[str]:
    """動いているコードのコミット (短いハッシュと日時)。どの時点の選び方で投稿したかを、投稿から確かめられるようにする。"""
    try:
        result = subprocess.run(
            ["git", "log", "-1", "--format=%h %cd", "--date=format:%Y-%m-%d %H:%M"],
            cwd=Path(__file__).resolve().parent, capture_output=True, text=True, timeout=10, check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    commit = result.stdout.strip()
    return f"コード {commit}" if commit else None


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


def make_card(picked: List[Dict[str, Any]], now: datetime) -> Optional[bytes]:
    """まとめの画像を作る。作れないとき (日本語フォントがないなど) は None を返し、文字だけで投稿する。"""
    fonts = find_fonts()
    if fonts is None:
        print("日本語フォントが見つからないため、画像は付けずに投稿します。")
        return None
    try:
        return render_card(picked, now, fonts)
    except (OSError, ValueError) as e:
        print(f"画像を作れなかったため、画像は付けずに投稿します ({type(e).__name__})。")
        return None


def webhook_urls() -> List[str]:
    """DISCORD_WEBHOOK_URL に並べた投稿先 (カンマか空白で区切る) を返す。"""
    return [url for url in re.split(r"[,\s]+", os.environ.get("DISCORD_WEBHOOK_URL", "")) if url]


def post_to_all(client: httpx.Client, urls: List[str], payload: Dict[str, Any], image: Optional[bytes]) -> int:
    """すべての投稿先に投稿し、投稿できた数を返す。失敗した投稿先があっても、残りには投稿する。"""
    succeeded = 0
    for number, url in enumerate(urls, start=1):
        # 投稿先は何番目かで示す。例外の文面には Webhook のURL (秘密の値) が入るため、状態コードか例外の種類だけを出す
        label = f"{number}番目の投稿先" if len(urls) > 1 else "Discord"
        try:
            post(client, url, payload, image)
            succeeded += 1
        except httpx.HTTPStatusError as e:
            print(f"{label}への投稿に失敗しました (HTTP {e.response.status_code})。")
        except httpx.HTTPError as e:
            print(f"{label}への投稿に失敗しました ({type(e).__name__})。")
    return succeeded


def main(argv: Optional[List[str]] = None, client: Optional[httpx.Client] = None) -> int:
    use_utf8_console()
    parser = argparse.ArgumentParser(description="新しく選ばれた記事を Discord に投稿する")
    parser.add_argument("--test", action="store_true", help="最近の記事で見た目だけ確かめる (投稿済みにはしない)")
    args = parser.parse_args(argv)

    load_dotenv()
    urls = webhook_urls()
    if not urls:
        print("DISCORD_WEBHOOK_URL が設定されていないため、Discord には投稿しません。")
        return 0
    raw_page_url = os.environ.get("NEWS_PAGE_URL")
    page_url = with_from(raw_page_url, "discord") if raw_page_url else None
    avatar_url = resolve_avatar_url(raw_page_url)

    initialize_database()
    # --test では、すでに投稿した記事や古い記事も含めて組み立てる
    if args.test:
        articles = get_related_articles_for_discord(within_hours=None, unposted_only=False)
    else:
        articles = get_related_articles_for_discord(within_hours=DISCORD_RECENT_HOURS)
    if not articles:
        print("新しく選ばれた記事がないため、Discord には投稿しません。")
        return 0

    now = datetime.now(timezone.utc)
    picked = pick_articles(articles, same_event_from(get_same_event_verdicts()))
    payload = build_payload(
        picked,
        now,
        page_url,
        title_prefix="(テスト) " if args.test else "",
        version=code_version(),
        avatar_url=avatar_url,
    )
    image = make_card(picked, now)
    with client or httpx.Client(timeout=REQUEST_TIMEOUT_SECONDS) as http:
        succeeded = post_to_all(http, urls, payload, image)
    if succeeded == 0:
        return 1

    # 1か所にでも投稿できたら投稿済みにする。失敗した投稿先に合わせて次回また流すと、投稿できた先に同じ記事が2回出るため
    if not args.test:
        mark_discord_posted([a["rss_url"] for a in articles])
    total = len(picked)
    listed = min(total, MAX_LISTED)
    where = f"{succeeded} か所の Discord" if len(urls) > 1 else "Discord"
    print(f"{where} に投稿しました。{total} 件のうち {listed} 件を並べ、残りは件数だけ出しました。" if total > listed else f"{where} に {total} 件の記事を投稿しました。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
