import csv

import judge_gemini
from test_filter import fake_llm, make_response  # noqa: F401 (fake_llm はフィクスチャとして使う)


def write_key(path, n):
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["id", "title", "url"])
        for i in range(1, n + 1):
            writer.writerow([str(i), f"記事{i}", f"https://example.com/{i}"])


def read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return [(r["id"], r["p_related"], r["llm_failed"]) for r in csv.DictReader(f)]


def test_rejudges_only_failed_articles(fake_llm, tmp_path, monkeypatch):  # noqa: F811
    key = tmp_path / "round_key.csv"
    write_key(key, 3)
    out = tmp_path / "round_gemini_gemini-2.5-flash-lite_itl.csv"
    monkeypatch.setenv("LLM_BATCH_SIZE", "10")
    monkeypatch.setattr("sys.argv", ["judge_gemini.py", str(key), "--prompt", "itl"])

    # 1回目: 記事2の結果だけが返らず失敗になる
    fake_llm.script.append(make_response([{"id": 0, "is_related": True, "reason": "a"}, {"id": 2, "is_related": False, "reason": "c"}]))
    judge_gemini.main()
    assert read(out) == [("1", "1", "0"), ("2", "", "1"), ("3", "0", "0")]
    assert "中央大学国際情報学部" in fake_llm.calls[0]["messages"][0]["content"]

    # 2回目: 失敗した記事2だけを送る
    fake_llm.script.append(make_response([{"id": 0, "is_related": True, "reason": "b"}]))
    judge_gemini.main()
    assert fake_llm.calls[1]["messages"][1]["content"].endswith("0: 記事2")
    assert read(out) == [("1", "1", "0"), ("2", "1", "0"), ("3", "0", "0")]
