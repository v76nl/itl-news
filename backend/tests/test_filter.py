import asyncio
import json
from types import SimpleNamespace

import pytest

import filter as flt


@pytest.mark.parametrize(
    "title, passed",
    [
        ("THE MANZAI 2026 決勝", False),
        ("Kitchen家電の新製品", False),
        ("Let it be", False),
        ("生成AIの活用", True),
        ("ＡＩ規制法案", True),
        ("OpenAIが新モデル", True),
        ("IT企業の決算", True),
        ("GoogleのPixel", True),
        ("個人情報が漏えい", True),
        ("秋サケ漁獲量", False),
    ],
)
def test_run_primary_filter(title, passed):
    assert (flt.run_primary_filter([{"title": title}]) != []) is passed


class StatusError(Exception):
    def __init__(self, message, status_code=None):
        super().__init__(message)
        self.status_code = status_code


def make_response(results):
    content = json.dumps({"results": results}, ensure_ascii=False)
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])


class FakeOpenAI:
    """呼び出しごとに用意した応答 (または例外) を順に返す偽の AsyncOpenAI。"""

    script = []
    calls = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    async def create(self, **kwargs):
        FakeOpenAI.calls.append(kwargs)
        step = FakeOpenAI.script.pop(0)
        if isinstance(step, Exception):
            raise step
        if callable(step):
            return step(kwargs)
        return step


@pytest.fixture
def fake_llm(monkeypatch):
    FakeOpenAI.script = []
    FakeOpenAI.calls = []
    sleeps = []

    async def fake_sleep(seconds):
        sleeps.append(seconds)

    monkeypatch.setattr(flt, "AsyncOpenAI", FakeOpenAI)
    monkeypatch.setattr(flt.asyncio, "sleep", fake_sleep)
    monkeypatch.setenv("GEMINI_API_KEY", "dummy")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_PAID", raising=False)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.setenv("LLM_BATCH_SIZE", "2")
    return SimpleNamespace(script=FakeOpenAI.script, calls=FakeOpenAI.calls, sleeps=sleeps)


def articles(n):
    return [{"title": f"記事{i}", "url": f"https://example.com/{i}"} for i in range(n)]


def outcome(result):
    return [(a["title"], a["is_related"], a["reason"], a["llm_failed"]) for a in result]


def run(items):
    return asyncio.run(flt.run_secondary_filter_async(items))


def test_secondary_all_success(fake_llm):
    fake_llm.script.extend([
        make_response([{"id": 0, "is_related": True, "reason": "AI"}, {"id": 1, "is_related": False, "reason": "無関係"}]),
        make_response([{"id": 0, "is_related": True, "reason": "漏えい"}]),
    ])
    result = run(articles(3))
    assert outcome(result) == [
        ("記事0", True, "AI", False),
        ("記事1", False, "無関係", False),
        ("記事2", True, "漏えい", False),
    ]
    assert fake_llm.sleeps == [4.5]
    first = fake_llm.calls[0]
    assert first["model"] == "gemini-2.5-flash-lite"
    assert first["response_format"] == {"type": "json_object"}
    assert first["messages"][1]["content"] == "以下のニュース記事タイトル (0〜1) をすべて判定してください:\n0: 記事0\n1: 記事1"
    assert "情報技術と社会の関係" in first["messages"][0]["content"]


def test_secondary_custom_system_prompt(fake_llm):
    fake_llm.script.append(make_response([{"id": 0, "is_related": True, "reason": "r"}]))
    asyncio.run(flt.run_secondary_filter_async(articles(1), "別の指示文"))
    assert fake_llm.calls[0]["messages"][0]["content"] == "別の指示文"


def test_secondary_missing_id_and_code_fence(fake_llm):
    fenced = make_response([{"id": 1, "is_related": True, "reason": "SNS"}])
    fenced.choices[0].message.content = "```json\n" + fenced.choices[0].message.content + "\n```"
    fake_llm.script.append(fenced)
    result = run(articles(2))
    assert outcome(result) == [
        ("記事0", False, "LLM応答に該当記事の判定結果が含まれていませんでした。", True),
        ("記事1", True, "SNS", False),
    ]


def test_secondary_transient_then_success(fake_llm):
    fake_llm.script.extend([
        StatusError("Service Unavailable", status_code=503),
        StatusError("Error code: 429 Rate limit"),
        make_response([{"id": 0, "is_related": True, "reason": "r"}]),
    ])
    result = run(articles(1))
    assert outcome(result) == [("記事0", True, "r", False)]
    assert fake_llm.sleeps == [10.0, 20.0]


def test_secondary_gives_up_after_max_retries(fake_llm):
    fake_llm.script.extend([StatusError("overloaded", status_code=503) for _ in range(5)])
    result = run(articles(1))
    assert result[0]["llm_failed"] is True
    assert result[0]["reason"] == "エラーにより判定失敗: overloaded"
    assert fake_llm.sleeps == [10.0, 20.0, 40.0, 80.0]


def test_secondary_daily_quota_stops_remaining_batches(fake_llm):
    fake_llm.script.extend([
        make_response([{"id": 0, "is_related": True, "reason": "a"}, {"id": 1, "is_related": True, "reason": "b"}]),
        StatusError("429 Quota exceeded for metric GenerateRequestsPerDay", status_code=429),
    ])
    result = run(articles(6))
    assert [a["llm_failed"] for a in result] == [False, False, True, True, True, True]
    assert result[2]["reason"] == "エラーにより判定失敗: 1日の無料枠制限に達しました。"
    assert result[4]["reason"] == "1日の無料枠制限に達したため判定をスキップしました。"
    assert len(fake_llm.calls) == 2


def test_secondary_non_transient_error(fake_llm):
    fake_llm.script.append(ValueError("invalid json"))
    result = run(articles(1))
    assert outcome(result) == [("記事0", False, "エラーにより判定失敗: invalid json", True)]
    assert fake_llm.sleeps == []


def test_secondary_paid_and_openrouter_settings(fake_llm, monkeypatch):
    monkeypatch.setenv("GEMINI_PAID", "true")
    fake_llm.script.extend([make_response([{"id": 0, "is_related": True, "reason": "r"}, {"id": 1, "is_related": True, "reason": "r"}])] * 2)
    run(articles(4))
    assert fake_llm.sleeps == [0.1]

    monkeypatch.delenv("GEMINI_API_KEY")
    monkeypatch.setenv("OPENROUTER_API_KEY", "dummy")
    fake_llm.sleeps.clear()
    fake_llm.calls.clear()
    fake_llm.script.extend([make_response([{"id": 0, "is_related": True, "reason": "r"}, {"id": 1, "is_related": True, "reason": "r"}])] * 2)
    run(articles(4))
    assert fake_llm.calls[0]["model"] == "openrouter/free"
    assert fake_llm.sleeps == [0.5]


def test_secondary_requires_api_key(fake_llm, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY")
    with pytest.raises(ValueError):
        run(articles(1))


@pytest.mark.parametrize(
    "message, status, transient",
    [
        ("Service Unavailable", 503, True),
        ("anything", 429, True),
        ("The model is overloaded", None, True),
        ("This model is currently experiencing high demand", None, True),
        ("UNAVAILABLE", None, True),
        ("Bad request", 400, False),
        ("Quota exceeded for GenerateRequestsPerDay", 429, False),
    ],
)
def test_is_transient_error(message, status, transient):
    assert flt._is_transient_error(StatusError(message, status), message) is transient


@pytest.mark.parametrize(
    "message",
    ["Context has 15000 tokens", "request id 5003", "invalid value 2500"],
)
def test_numbers_inside_other_words_are_not_transient(message):
    assert flt._is_transient_error(ValueError(message), message) is False


def test_status_code_in_message_is_transient():
    message = "Error code: 503 - Service Unavailable"
    assert flt._is_transient_error(ValueError(message), message) is True
