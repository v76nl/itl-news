import asyncio
import json
import math

import httpx
import pytest

import database as db
import source_llm
import sources


def test_needs_check():
    assert sources.needs_check("www.vietnam.vn")
    assert sources.needs_check("www.reuters.com")
    # .jp と、直接取得しているフィードのサイトは分類しない
    assert not sources.needs_check("www.yomiuri.co.jp")
    assert not sources.needs_check("gigazine.net")
    assert not sources.needs_check("news.google.com")
    assert not sources.needs_check("")


def test_is_readable():
    assert sources.is_readable("日本経済新聞")
    assert sources.is_readable("Bloomberg.com")
    assert sources.is_readable("ＮＨＫ・ニュース【速報】")
    assert not sources.is_readable("조선일보")


def test_apply_verdict():
    verdicts = {
        "www.chosun.com": {"category": "foreign_press", "name": "朝鮮日報"},
        "www.tikr.com": {"category": "excluded", "name": None},
        "www.reuters.com": {"category": "foreign_press", "name": "ロイター"},
    }
    assert sources.apply_verdict("https://www.chosun.com/jp/1", "조선일보", verdicts) == "朝鮮日報"
    assert sources.apply_verdict("https://www.tikr.com/ja/blog/x", "TIKR", verdicts) is None
    # 読める媒体名は替えない
    assert sources.apply_verdict("https://www.reuters.com/x", "Reuters", verdicts) == "Reuters"
    # 分類していないサイトはそのまま
    assert sources.apply_verdict("https://unknown.example/x", "Unknown", verdicts) == "Unknown"


def test_load_overrides(tmp_path):
    path = tmp_path / "overrides.json"
    assert sources.load_overrides(str(path)) == {}
    path.write_text(json.dumps({"WWW.Example.com": {"category": "excluded", "note": "理由"}}), encoding="utf-8")
    assert sources.load_overrides(str(path)) == {"www.example.com": {"category": "excluded", "note": "理由"}}
    path.write_text(json.dumps({"x.example": {"category": "spam"}}), encoding="utf-8")
    with pytest.raises(ValueError):
        sources.load_overrides(str(path))


def test_read_category_and_name():
    assert source_llm.read_category({"D": 0.7, "E": 0.3}) == "foreign_press"
    assert source_llm.read_category({"Y": 1.0}) is None
    assert source_llm.read_name("朝鮮日報\n説明") == "朝鮮日報"
    assert source_llm.read_name("조선일보") is None
    assert source_llm.read_name("この媒体は韓国の大手新聞社で、日本語版も出しています。") is None
    assert source_llm.read_name("") is None


def logprob_reply(letter):
    return {"message": {"content": ""}, "logprobs": [{"token": letter, "top_logprobs": [{"token": letter, "logprob": math.log(1.0)}]}]}


def save_google_articles():
    db.save_articles([
        {"url": "https://news.google.com/rss/articles/1", "resolved_url": "https://www.chosun.com/jp/1", "title": "個人情報流出 - 조선일보", "is_related": True},
        {"url": "https://news.google.com/rss/articles/2", "resolved_url": "https://www.tikr.com/ja/blog/2", "title": "AI規制の行方 - TIKR", "is_related": True},
        {"url": "https://news.google.com/rss/articles/3", "resolved_url": "https://www.yomiuri.co.jp/3", "title": "サイバー攻撃 - 読売新聞", "is_related": True},
        {"url": "https://news.google.com/rss/articles/4", "title": "展開できていない記事 - 某紙", "is_related": True},
        {"url": "https://news.google.com/rss/articles/5", "resolved_url": "https://www.example.com/5", "title": "関係ない記事 - Example", "is_related": False},
    ])


def test_classify_pending_sources_and_export(backend_dir, monkeypatch):
    db.initialize_database()
    save_google_articles()
    replies = {"www.chosun.com": "D", "www.tikr.com": "E"}
    asked = []

    def handler(request):
        if request.url.path == "/api/generate":
            return httpx.Response(200, json={})
        body = json.loads(request.content)
        content = body["messages"][-1]["content"]
        host = content.splitlines()[1].removeprefix("アドレス: ")
        if body["messages"][0]["content"] == source_llm.NAME_PROMPT:
            return httpx.Response(200, json={"message": {"content": "朝鮮日報"}})
        asked.append(host)
        return httpx.Response(200, json=logprob_reply(replies[host]))

    real_client = httpx.AsyncClient
    monkeypatch.setattr(source_llm.httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))

    assert asyncio.run(source_llm.classify_pending_sources("http://ollama.test", "m")) == 2
    # .jp・展開できていない記事・関係ない記事のサイトは聞かない
    assert sorted(asked) == ["www.chosun.com", "www.tikr.com"]
    assert db.get_source_verdicts() == {
        "www.chosun.com": {"category": "foreign_press", "name": "朝鮮日報"},
        "www.tikr.com": {"category": "excluded", "name": None},
    }
    # 2回目は、分類したサイトを聞き直さない
    asked.clear()
    assert asyncio.run(source_llm.classify_pending_sources("http://ollama.test", "m")) == 0
    assert asked == []

    db.export_related_articles_to_json("news.json")
    with open("news.json", encoding="utf-8") as f:
        shown = {a["url"]: a["source"] for a in json.load(f)}
    assert shown == {
        "https://www.chosun.com/jp/1": "朝鮮日報",
        "https://www.yomiuri.co.jp/3": "読売新聞",
        "https://news.google.com/rss/articles/4": "某紙",
    }
    assert {a["url"] for a in db.get_related_articles_for_discord(within_hours=None)} == set(shown)


def test_overrides_take_precedence(backend_dir):
    db.initialize_database()
    save_google_articles()
    db.save_source_verdicts({"www.chosun.com": {"category": "foreign_press", "name": "朝鮮日報", "judged_by": "m"}})
    (backend_dir / "source_overrides.json").write_text(json.dumps({"www.chosun.com": {"category": "excluded"}}), encoding="utf-8")
    assert db.get_source_verdicts()["www.chosun.com"]["category"] == "excluded"
    assert "https://www.chosun.com/jp/1" not in {a["url"] for a in db.get_related_articles_for_discord(within_hours=None)}
