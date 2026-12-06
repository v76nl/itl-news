import json
import sqlite3
from datetime import datetime, timezone
from email.parser import BytesParser
from email.policy import HTTP

import httpx
import pytest

import database as db
import notify_discord as nd

WEBHOOK = "https://discord.test/api/webhooks/1/secret-token"
NOW = datetime(2026, 12, 6, 0, 30, tzinfo=timezone.utc)  # 日本時間 12/6 (日) 9:30


def related(url, title, pub_date="Sat, 05 Dec 2026 01:00:00 GMT", **extra):
    return {"url": url, "title": title, "pub_date": pub_date, "is_related": True, "reason": "r", **extra}


def parse_request(request: httpx.Request):
    """投稿の中身 (JSON) と、付けたファイル (名前 -> バイト列) を取り出す。"""
    content_type = request.headers["content-type"]
    if content_type.startswith("application/json"):
        return json.loads(request.content), {}
    message = BytesParser(policy=HTTP).parsebytes(f"Content-Type: {content_type}\r\n\r\n".encode() + request.content)
    payload, files = None, {}
    for part in message.iter_parts():
        if part.get_param("name", header="content-disposition") == "payload_json":
            payload = json.loads(part.get_content())
        else:
            files[part.get_filename()] = part.get_payload(decode=True)
    return payload, files


def recorder(status=204):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload, files = parse_request(request)
        calls.append({"url": str(request.url), "json": payload, "files": files})
        return httpx.Response(status)

    return calls, httpx.Client(transport=httpx.MockTransport(handler))


@pytest.fixture
def env(backend_dir, monkeypatch):
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", WEBHOOK)
    monkeypatch.delenv("NEWS_PAGE_URL", raising=False)
    # 手元の .env を読まないようにする
    monkeypatch.setattr(nd, "load_dotenv", lambda: None)
    # 画像は test_news_card.py で確かめるので、ここでは文字だけで投稿する
    monkeypatch.setattr(nd, "find_fonts", lambda: None)
    db.initialize_database()
    return backend_dir


def set_created_at(url, value):
    conn = sqlite3.connect("news_data.db")
    conn.execute("UPDATE articles SET created_at = ? WHERE url = ?", (value, url))
    conn.commit()
    conn.close()


def test_build_payload_lists_newest_first_and_dedupes():
    articles = [
        {"rss_url": "a", "url": "https://a", "headline": "古い記事", "source": "ITmedia", "pub_date": "Fri, 04 Dec 2026 01:00:00 GMT"},
        {"rss_url": "b", "url": "https://b", "headline": "新しい記事", "source": "NHKニュース", "pub_date": "Sat, 05 Dec 2026 03:05:00 GMT"},
        {"rss_url": "c", "url": "https://c", "headline": "新しい記事", "source": "Yahoo!ニュース", "pub_date": "Sat, 05 Dec 2026 03:00:00 GMT"},
    ]
    payload = nd.build_payload(articles, NOW, page_url=None)
    embed = payload["embeds"][0]
    assert embed["title"] == "12月6日 (日) の iTL ニュース"
    assert embed["description"] == (
        "**[新しい記事](https://b)**\nNHKニュース ・ 12:05\n\n"
        "**[古い記事](https://a)**\nITmedia ・ 10:00"
    )
    assert payload["allowed_mentions"] == {"parse": []}


def test_build_payload_escapes_markdown_and_links_rest_to_page():
    articles = [
        {"rss_url": str(i), "url": f"https://x/{i}", "headline": f"記事{i}", "source": "S", "pub_date": None}
        for i in range(nd.MAX_LISTED + 2)
    ]
    articles[0]["headline"] = "[速報] *AI* の_話"
    payload = nd.build_payload(articles, NOW, page_url="https://p/?from=discord")
    description = payload["embeds"][0]["description"]
    assert "**[\\[速報\\] \\*AI\\* の\\_話](https://x/0)**" in description
    assert description.endswith("ほか 2 件は[一覧](https://p/?from=discord)で")
    assert payload["embeds"][0]["url"] == "https://p/?from=discord"


def test_pick_articles_sorts_by_recommend_score_and_drops_similar_headlines():
    def article(headline, recommend_score, pub_date="Sat, 05 Dec 2026 01:00:00 GMT"):
        return {"rss_url": headline, "url": "u", "headline": headline, "source": "S", "pub_date": pub_date, "recommend_score": recommend_score}

    picked = nd.pick_articles([
        article("新しいけれど関わりの薄い勉強会の告知", 2.0, "Sat, 05 Dec 2026 05:00:00 GMT"),
        article("スコアがまだ付いていない新しい記事", None, "Sat, 05 Dec 2026 06:00:00 GMT"),
        article("109シネマズ、不正アクセスで全館休館 170万件漏えいか", 5.0),
        article("109シネマズ 不正アクセス影響で全劇場を休館 会員情報約170万件漏えいの可能性", 4.9),
        article("佐川急便、5千万件超が流出か 個人情報、不正アクセスで", 4.9),
    ])
    assert [a["headline"] for a in picked] == [
        "109シネマズ、不正アクセスで全館休館 170万件漏えいか",
        "佐川急便、5千万件超が流出か 個人情報、不正アクセスで",
        "新しいけれど関わりの薄い勉強会の告知",
        "スコアがまだ付いていない新しい記事",
    ]


def test_is_similar_needs_long_enough_headlines():
    assert not nd.is_similar("古い記事", "新しい記事")
    assert nd.is_similar("記事", "記事")


def test_with_from_keeps_existing_query():
    assert nd.with_from("https://u.github.io/itl-news-curator/", "discord") == "https://u.github.io/itl-news-curator/?from=discord"
    assert nd.with_from("https://p/?a=1", "discord") == "https://p/?a=1&from=discord"


def test_main_posts_only_new_articles_and_marks_them(env):
    db.save_articles([
        related("https://www.itmedia.co.jp/new", "新しく選ばれた記事"),
        related("https://www.itmedia.co.jp/old", "投稿を始める前の記事"),
        {"url": "https://x/unrelated", "title": "関係ない記事", "is_related": False},
    ])
    set_created_at("https://www.itmedia.co.jp/old", "2026-11-30 00:00:00")

    calls, client = recorder()
    assert nd.main([], client=client) == 0
    assert len(calls) == 1
    assert calls[0]["url"] == WEBHOOK
    description = calls[0]["json"]["embeds"][0]["description"]
    assert "新しく選ばれた記事" in description and "ITmedia" in description
    assert "投稿を始める前の記事" not in description and "関係ない記事" not in description

    # 2回目は、投稿済みの記事を流さない
    calls, client = recorder()
    assert nd.main([], client=client) == 0
    assert calls == []


def test_main_test_mode_does_not_mark_posted(env):
    db.save_articles([related("https://a/1", "記事")])
    set_created_at("https://a/1", "2026-11-30 00:00:00")

    calls, client = recorder()
    assert nd.main(["--test"], client=client) == 0
    assert calls[0]["json"]["embeds"][0]["title"].startswith("(テスト) ")

    calls, client = recorder()
    assert nd.main(["--test"], client=client) == 0
    assert len(calls) == 1


def test_main_failure_hides_webhook_and_keeps_unposted(env, capsys):
    db.save_articles([related("https://a/1", "記事")])
    calls, client = recorder(status=404)
    assert nd.main([], client=client) == 1
    out = capsys.readouterr().out
    assert "HTTP 404" in out and "secret-token" not in out

    calls, client = recorder()
    assert nd.main([], client=client) == 0
    assert len(calls) == 1


def test_main_without_webhook_does_nothing(env, monkeypatch, capsys):
    monkeypatch.delenv("DISCORD_WEBHOOK_URL")
    db.save_articles([related("https://a/1", "記事")])
    assert nd.main([]) == 0
    assert "設定されていない" in capsys.readouterr().out


def test_main_attaches_card_image(env, monkeypatch):
    monkeypatch.setattr(nd, "find_fonts", lambda: object())
    monkeypatch.setattr(nd, "render_card", lambda articles, now, fonts: b"PNG")
    db.save_articles([related("https://a/1", "記事")])

    calls, client = recorder()
    assert nd.main([], client=client) == 0
    assert calls[0]["files"] == {nd.CARD_FILENAME: b"PNG"}
    assert calls[0]["json"]["embeds"][0]["image"] == {"url": f"attachment://{nd.CARD_FILENAME}"}
