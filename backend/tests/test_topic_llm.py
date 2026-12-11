import asyncio
import json
import math
import sqlite3

import httpx

import database as db
import selection
import topic_llm


def reply(probabilities):
    """最初のトークンの候補と確率を持つ、Ollama の応答。"""
    candidates = [{"token": token, "logprob": math.log(p)} for token, p in probabilities.items()]
    return {"message": {"content": ""}, "logprobs": [{"token": candidates[0]["token"], "top_logprobs": candidates}]}


def test_read_topics_keeps_likely_topics_in_order():
    assert topic_llm.read_topics({"D": 0.5, "C": 0.45, "E": 0.05}) == ["law", "security"]
    assert topic_llm.read_topics({"A": 0.9, "D": 0.1, "Y": 5.0}) == ["ai"]
    assert topic_llm.read_topics({"Y": 1.0}) is None


def test_tag_pending_articles_and_export(backend_dir, monkeypatch):
    db.initialize_database()
    db.save_articles([
        {"url": "https://www.itmedia.co.jp/1", "title": "英、サイバー攻撃の身代金支払い禁止へ", "is_related": True},
        {"url": "https://www.itmedia.co.jp/2", "title": "答えない記事", "is_related": True},
        {"url": "https://www.itmedia.co.jp/3", "title": "関係ない記事", "is_related": False},
    ])
    replies = {"英、サイバー攻撃の身代金支払い禁止へ": {"D": 0.52, "C": 0.48}, "答えない記事": {"Y": 1.0}}
    asked = []

    def handler(request):
        if request.url.path == "/api/generate":
            return httpx.Response(200, json={})
        headline = json.loads(request.content)["messages"][-1]["content"]
        asked.append(headline)
        return httpx.Response(200, json=reply(replies[headline]))

    real_client = httpx.AsyncClient
    monkeypatch.setattr(topic_llm.httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))

    assert asyncio.run(topic_llm.tag_pending_articles("http://ollama.test", "m")) == 1
    conn = sqlite3.connect("news_data.db")
    stored = dict(conn.execute("SELECT url, topics FROM articles"))
    conn.close()
    assert stored == {"https://www.itmedia.co.jp/1": "law,security", "https://www.itmedia.co.jp/2": None, "https://www.itmedia.co.jp/3": None}
    assert "関係ない記事" not in asked

    db.export_related_articles_to_json("news.json")
    with open("news.json", encoding="utf-8") as f:
        shown = {a["url"]: a["topics"] for a in json.load(f)}
    assert shown == {"https://www.itmedia.co.jp/1": ["law", "security"], "https://www.itmedia.co.jp/2": []}

    # 2回目は、タグを付けられなかった記事だけを聞く
    asked.clear()
    asyncio.run(topic_llm.tag_pending_articles("http://ollama.test", "m"))
    assert asked == ["答えない記事"]


def test_only_signage_articles_are_tagged(backend_dir):
    db.initialize_database()
    db.save_articles([
        {"url": f"https://www.itmedia.co.jp/{i}", "title": "".join(chr(0x4E00 + i * 16 + k) for k in range(12)), "pub_date": "Fri, 11 Dec 2026 00:00:00 GMT", "is_related": True}
        for i in range(selection.SIGNAGE_COUNT + 5)
    ])
    assert len(db.get_signage_articles_without_topics()) == selection.SIGNAGE_COUNT
