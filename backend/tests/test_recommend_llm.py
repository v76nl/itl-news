import asyncio
import json
import math
import sqlite3

import httpx
import pytest

import database as db
import recommend_llm


def reply(probabilities):
    """最初のトークンの候補と確率を持つ、Ollama の応答。"""
    candidates = [{"token": token, "logprob": math.log(p)} for token, p in probabilities.items()]
    return {"message": {"content": ""}, "logprobs": [{"token": candidates[0]["token"], "top_logprobs": candidates}]}


def test_read_score_weights_levels_by_probability():
    assert recommend_llm.read_score(reply({"5": 0.6, "4": 0.2})) == pytest.approx(4.75)
    # 数字以外の候補は数えない
    assert recommend_llm.read_score(reply({"3": 0.5, "Y": 0.5})) == pytest.approx(3.0)
    assert recommend_llm.read_score(reply({"Y": 1.0})) is None


def test_score_pending_articles(backend_dir, monkeypatch):
    db.initialize_database()
    db.save_articles([
        {"url": "https://x/1", "title": "大規模な漏えい", "is_related": True},
        {"url": "https://x/2", "title": "勉強会の告知", "is_related": True},
        {"url": "https://x/3", "title": "数字で答えない記事", "is_related": True},
        {"url": "https://x/4", "title": "関係ない記事", "is_related": False},
    ])
    replies = {"大規模な漏えい": {"5": 0.9, "4": 0.1}, "勉強会の告知": {"2": 1.0}, "数字で答えない記事": {"N": 1.0}}
    asked = []

    def handler(request):
        if request.url.path == "/api/generate":
            return httpx.Response(200, json={})
        headline = json.loads(request.content)["messages"][-1]["content"]
        asked.append(headline)
        return httpx.Response(200, json=reply(replies[headline]))

    real_client = httpx.AsyncClient
    monkeypatch.setattr(recommend_llm.httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))

    assert asyncio.run(recommend_llm.score_pending_articles("http://ollama.test", "m")) == 2
    conn = sqlite3.connect("news_data.db")
    scores = dict(conn.execute("SELECT url, recommend_score FROM articles"))
    conn.close()
    assert scores == {"https://x/1": pytest.approx(4.9), "https://x/2": 2.0, "https://x/3": None, "https://x/4": None}
    assert "関係ない記事" not in asked

    # 2回目は、スコアの付かなかった記事だけを回す
    asked.clear()
    asyncio.run(recommend_llm.score_pending_articles("http://ollama.test", "m"))
    assert asked == ["数字で答えない記事"]
