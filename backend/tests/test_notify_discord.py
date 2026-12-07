import json
import sqlite3
from datetime import datetime, timezone
from email.parser import BytesParser
from email.policy import HTTP

import httpx
import pytest

import database as db
import notify_discord as nd
from selection import pick_articles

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


def recorder(status=204, status_by_url=None):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload, files = parse_request(request)
        calls.append({"url": str(request.url), "json": payload, "files": files})
        return httpx.Response((status_by_url or {}).get(str(request.url), status))

    return calls, httpx.Client(transport=httpx.MockTransport(handler))


@pytest.fixture
def env(backend_dir, monkeypatch):
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", WEBHOOK)
    monkeypatch.delenv("NEWS_PAGE_URL", raising=False)
    monkeypatch.delenv("DISCORD_AVATAR_URL", raising=False)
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
    payload = nd.build_payload(pick_articles(articles), NOW, page_url=None)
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
    payload = nd.build_payload(pick_articles(articles), NOW, page_url="https://p/?from=discord", version="コード abc1234 2026-12-07 12:00")
    description = payload["embeds"][0]["description"]
    assert "**[\\[速報\\] \\*AI\\* の\\_話](https://x/0)**" in description
    assert description.endswith("ほか 2 件は一覧で\nhttps://p/?from=discord")
    assert payload["embeds"][0]["url"] == "https://p/?from=discord"
    assert payload["embeds"][0]["footer"] == {"text": "コード abc1234 2026-12-07 12:00"}


def test_code_version_shows_commit():
    version = nd.code_version()
    assert version is not None and version.startswith("コード ")


def test_with_from_keeps_existing_query():
    assert nd.with_from("https://u.github.io/itl-news/", "discord") == "https://u.github.io/itl-news/?from=discord"
    assert nd.with_from("https://p/?a=1", "discord") == "https://p/?a=1&from=discord"


def test_resolve_avatar_url(monkeypatch):
    monkeypatch.delenv("DISCORD_AVATAR_URL", raising=False)
    assert nd.resolve_avatar_url(None) is None
    assert nd.resolve_avatar_url("https://u.github.io/itl-news") == "https://u.github.io/itl-news/icon-512.png"
    assert nd.resolve_avatar_url("https://u.github.io/itl-news/?a=1") == "https://u.github.io/itl-news/icon-512.png"
    monkeypatch.setenv("DISCORD_AVATAR_URL", "https://cdn.example/custom.png")
    assert nd.resolve_avatar_url("https://u.github.io/itl-news") == "https://cdn.example/custom.png"


def test_build_payload_sets_avatar_url_when_given():
    payload = nd.build_payload([], NOW, page_url=None, avatar_url="https://u.github.io/itl-news/icon-512.png")
    assert payload["avatar_url"] == "https://u.github.io/itl-news/icon-512.png"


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


def test_main_posts_to_every_webhook_and_marks_if_any_succeeded(env, monkeypatch, capsys):
    second = "https://discord.test/api/webhooks/2/other-secret"
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", f"{WEBHOOK}, {second}")
    db.save_articles([related("https://a/1", "記事")])

    # 1つ目が失敗しても2つ目には投稿し、投稿済みにする
    calls, client = recorder(status_by_url={WEBHOOK: 500})
    assert nd.main([], client=client) == 0
    assert [c["url"] for c in calls] == [WEBHOOK, second]
    out = capsys.readouterr().out
    assert "1番目の投稿先への投稿に失敗しました (HTTP 500)" in out and "1 か所の Discord に" in out
    assert "secret" not in out

    calls, client = recorder()
    assert nd.main([], client=client) == 0
    assert calls == []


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
