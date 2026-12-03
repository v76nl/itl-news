"""各スクリプトの出力 (ファイル・DB・標準出力) を、保存済みの正解 (tests/golden/) と比べる。

正解を作り直すときは UPDATE_GOLDEN=1 を付けて実行する。
"""

import asyncio
import copy
import json
import os
import sqlite3
import sys
from pathlib import Path

import pytest

import check_db
import dump_rss
import export_annotation
import main as pipeline
from conftest import SAMPLE_ARTICLES

GOLDEN_DIR = Path(__file__).parent / "golden"


def check_golden(name: str, actual: str):
    # 改行コード (CSV の CRLF) や BOM も含めて比べるため、バイト列で比較する
    path = GOLDEN_DIR / name
    data = actual.encode("utf-8")
    if os.environ.get("UPDATE_GOLDEN"):
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(data)
        return
    assert data == path.read_bytes(), f"{name} が正解と食い違っている"


def db_dump(path="news_data.db") -> str:
    conn = sqlite3.connect(path)
    try:
        rows = conn.execute(
            "SELECT url, resolved_url, title, pub_date, is_related, reason, word_filter_passed, ai_filter_passed FROM articles ORDER BY url"
        ).fetchall()
    finally:
        conn.close()
    return "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n"


def fake_secondary(articles):
    async def run(items):
        for a in items:
            if "漏えい" in a["title"]:
                a.update(is_related=False, reason="一時的な失敗", llm_failed=True)
            else:
                a.update(is_related="AI" in a["title"], reason=f"判定: {a['title']}", llm_failed=False)
        return items
    return run


async def fake_resolve(urls):
    return {u: u.replace("https://news.google.com/rss/articles/", "https://resolved.example/") for u in urls if "news.google.com" in u}


async def fake_unavailable(url, model):
    return False


@pytest.fixture
def pipeline_env(backend_dir, frozen_now, monkeypatch):
    monkeypatch.setattr(pipeline, "fetch_rss_articles", lambda: copy.deepcopy(SAMPLE_ARTICLES))
    monkeypatch.setattr(pipeline, "run_secondary_filter_async", fake_secondary(None))
    monkeypatch.setattr(pipeline, "resolve_urls_async", fake_resolve)
    monkeypatch.setattr(pipeline.local_llm, "is_available", fake_unavailable)
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://ollama.test")
    monkeypatch.delenv("OLLAMA_MODEL", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "dummy")
    monkeypatch.delenv("MAX_ARTICLE_AGE_DAYS", raising=False)
    monkeypatch.delenv("LLM_MAX_ARTICLES_PER_RUN", raising=False)
    return backend_dir


def test_pipeline_first_and_second_run(pipeline_env, capsys):
    asyncio.run(pipeline.main())
    first_out = capsys.readouterr().out
    asyncio.run(pipeline.main())
    second_out = capsys.readouterr().out

    check_golden("pipeline_stdout_first.txt", first_out)
    check_golden("pipeline_stdout_second.txt", second_out)
    check_golden("pipeline_db.jsonl", db_dump())
    backend_json = (pipeline_env / "news.json").read_bytes().decode("utf-8")
    frontend_json = (pipeline_env.parent / "frontend" / "public" / "news.json").read_bytes().decode("utf-8")
    assert backend_json == frontend_json
    check_golden("pipeline_news.json", backend_json)


def test_pipeline_limits_llm_articles(pipeline_env, monkeypatch, capsys):
    many = [{"title": f"AIの記事{i}", "url": f"https://example.com/{i}", "pub_date": None} for i in range(105)]
    monkeypatch.setattr(pipeline, "fetch_rss_articles", lambda: copy.deepcopy(many))
    asyncio.run(pipeline.main())
    out = capsys.readouterr().out
    assert "先頭 100 件のみを判定します" in out
    conn = sqlite3.connect("news_data.db")
    assert conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0] == 100
    conn.close()


def test_pipeline_no_articles(pipeline_env, monkeypatch, capsys):
    monkeypatch.setattr(pipeline, "fetch_rss_articles", lambda: [])
    asyncio.run(pipeline.main())
    check_golden("pipeline_stdout_empty.txt", capsys.readouterr().out)
    assert json.loads((pipeline_env / "news.json").read_bytes().decode("utf-8")) == []


def test_pipeline_all_rejected_by_primary(pipeline_env, monkeypatch, capsys):
    monkeypatch.setattr(pipeline, "fetch_rss_articles", lambda: [{"title": "秋サケ", "url": "https://x/1", "pub_date": None}])
    asyncio.run(pipeline.main())
    check_golden("pipeline_stdout_rejected.txt", capsys.readouterr().out)


@pytest.mark.parametrize("resolve", [False, True])
def test_export_annotation(backend_dir, frozen_now, monkeypatch, capsys, resolve):
    import database
    database.initialize_database()
    database.save_articles([
        {"url": "https://news.google.com/rss/articles/AAA", "resolved_url": None, "title": "生成AIの新モデルを発表 - ITmedia", "is_related": True, "reason": "AIの話題", "word_filter_passed": True, "ai_filter_passed": True},
        {"url": "https://news.web.nhk/a/1", "title": "秋サケ漁獲量がほぼ半減", "is_related": False, "reason": "1次フィルター（キーワード不一致）により除外", "word_filter_passed": False, "ai_filter_passed": None},
    ])
    monkeypatch.setattr(export_annotation, "fetch_rss_articles", lambda: copy.deepcopy(SAMPLE_ARTICLES))
    monkeypatch.setattr(export_annotation, "resolve_urls_async", fake_resolve)
    argv = ["export_annotation.py", "-o", "ann"] + ([] if resolve else ["--no-resolve"])
    monkeypatch.setattr(sys, "argv", argv)
    export_annotation.main()

    suffix = "resolve" if resolve else "noresolve"
    check_golden(f"export_annotation_{suffix}.csv", (backend_dir / "ann.csv").read_bytes().decode("utf-8"))
    check_golden(f"export_annotation_{suffix}_key.csv", (backend_dir / "ann_key.csv").read_bytes().decode("utf-8"))
    meta = json.loads((backend_dir / "ann_meta.json").read_bytes().decode("utf-8"))
    meta.pop("fetched_at")
    check_golden(f"export_annotation_{suffix}_meta.json", json.dumps(meta, ensure_ascii=False, indent=2))
    check_golden(f"export_annotation_{suffix}_stdout.txt", capsys.readouterr().out)


def test_export_annotation_excludes_known(tmp_path):
    key = tmp_path / "prev_key.csv"
    key.write_text("id,title,url\n1,前の回の記事,https://a/1\n2,別URLで届いた記事,https://a/2\n", encoding="utf-8")
    articles = [
        {"title": "前の回の記事", "url": "https://a/1"},
        {"title": "別URLで届いた記事", "url": "https://b/2"},
        {"title": "新しい記事", "url": "https://a/3"},
    ]
    urls, titles = export_annotation.load_known_articles([str(key)])
    assert [a["title"] for a in export_annotation.exclude_known(articles, urls, titles)] == ["新しい記事"]


@pytest.mark.parametrize("fmt", ["jsonl", "csv"])
def test_dump_rss(backend_dir, monkeypatch, capsys, fmt):
    monkeypatch.setattr(dump_rss, "fetch_rss_articles", lambda: copy.deepcopy(SAMPLE_ARTICLES))
    monkeypatch.setattr(sys, "argv", ["dump_rss.py", "--format", fmt])
    dump_rss.main()
    content = (backend_dir / f"rss_snapshot.{fmt}").read_bytes()
    check_golden(f"dump_rss.{fmt}", content.decode("utf-8"))
    assert not (backend_dir / f"rss_snapshot.{fmt}.tmp").exists()


def test_check_db(backend_dir, capsys):
    check_db.check_database()
    check_golden("check_db_missing.txt", capsys.readouterr().out)
    import database
    database.initialize_database()
    database.save_articles([
        {"url": "https://a", "title": "A", "is_related": True, "word_filter_passed": True, "ai_filter_passed": True},
        {"url": "https://b", "title": "B", "is_related": False, "word_filter_passed": True, "ai_filter_passed": False},
        {"url": "https://c", "title": "C", "is_related": False, "word_filter_passed": False, "ai_filter_passed": None},
    ])
    check_db.check_database()
    check_golden("check_db_stats.txt", capsys.readouterr().out)


def test_reset_run_removes_outputs_then_runs_pipeline(backend_dir, monkeypatch, capsys):
    import reset_run

    for path in ["news_data.db", "news.json", "../frontend/public/news.json"]:
        (backend_dir / path).write_text("old", encoding="utf-8")
    seen = {}

    async def fake_main():
        seen["remaining"] = [p for p in ["news_data.db", "news.json", "../frontend/public/news.json"] if (backend_dir / p).exists()]

    monkeypatch.setattr(pipeline, "main", fake_main)
    reset_run.main()
    assert seen["remaining"] == []
    assert "メイン処理 (src/main.py) を実行します..." in capsys.readouterr().out


def test_pipeline_llm_limit_from_env(pipeline_env, monkeypatch, capsys):
    many = [{"title": f"AIの記事{i}", "url": f"https://example.com/{i}", "pub_date": None} for i in range(10)]
    monkeypatch.setattr(pipeline, "fetch_rss_articles", lambda: copy.deepcopy(many))
    monkeypatch.setenv("LLM_MAX_ARTICLES_PER_RUN", "3")
    asyncio.run(pipeline.main())
    assert "先頭 3 件のみを判定します" in capsys.readouterr().out
    conn = sqlite3.connect("news_data.db")
    assert conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0] == 3
    conn.close()


def test_pipeline_prefers_local_llm(pipeline_env, monkeypatch, capsys):
    many = [{"title": f"AIの記事{i}", "url": f"https://example.com/{i}", "pub_date": None} for i in range(105)]
    monkeypatch.setattr(pipeline, "fetch_rss_articles", lambda: copy.deepcopy(many))

    async def available(url, model):
        return True

    async def fake_local(items, url, model):
        for a in items:
            a.update(is_related=True, reason="r", llm_failed=False, judged_by=model)
        return items

    monkeypatch.setattr(pipeline.local_llm, "is_available", available)
    monkeypatch.setattr(pipeline.local_llm, "run_local_filter_async", fake_local)
    asyncio.run(pipeline.main())
    assert "件のみを判定します" not in capsys.readouterr().out
    conn = sqlite3.connect("news_data.db")
    # ローカルLLMには件数の上限をかけず、判定したモデルを記録する
    assert conn.execute("SELECT COUNT(*), MIN(judged_by) FROM articles").fetchone() == (105, "gemma4:26b-a4b")
    conn.close()


def test_pipeline_without_any_llm_keeps_articles_for_next_run(pipeline_env, monkeypatch, capsys):
    monkeypatch.delenv("GEMINI_API_KEY")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    asyncio.run(pipeline.main())
    out = capsys.readouterr().out
    assert "2次フィルターを飛ばします" in out
    conn = sqlite3.connect("news_data.db")
    # 1次フィルターを通った記事は保存せず、次回の実行で判定する
    assert conn.execute("SELECT COUNT(*) FROM articles WHERE word_filter_passed = 1").fetchone()[0] == 0
    conn.close()


def test_rejudge_overwrites_with_local_llm(pipeline_env, monkeypatch, capsys):
    import rejudge

    asyncio.run(pipeline.main())
    capsys.readouterr()

    async def available(url, model):
        return True

    async def fake_local(items, url, model):
        # 「AI」を含む記事の判定を反対にし、1件は失敗させる
        for i, a in enumerate(items):
            if i == 0:
                a.update(is_related=False, reason="失敗", llm_failed=True)
            else:
                a.update(is_related="AI" not in a["title"], reason="判定し直し", llm_failed=False, judged_by=model)
        return items

    monkeypatch.setattr(rejudge.local_llm, "is_available", available)
    monkeypatch.setattr(rejudge.local_llm, "run_local_filter_async", fake_local)
    before = db_dump()
    assert asyncio.run(rejudge.rejudge()) == 0
    out = capsys.readouterr().out
    assert "件を判定し直しました" in out and "1 件は判定に失敗した" in out

    conn = sqlite3.connect("news_data.db")
    rows = conn.execute("SELECT title, is_related, ai_filter_passed, judged_by FROM articles WHERE reason = '判定し直し'").fetchall()
    conn.close()
    assert rows and all(r[1] == r[2] == int("AI" not in r[0]) and r[3] == "gemma4:26b-a4b" for r in rows)
    assert before != db_dump()


def test_rejudge_stops_without_local_llm(pipeline_env, capsys):
    import rejudge

    asyncio.run(pipeline.main())
    before = db_dump()
    assert asyncio.run(rejudge.rejudge()) == 1
    assert "判定し直さずに終わります" in capsys.readouterr().out
    assert before == db_dump()
