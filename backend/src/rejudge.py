"""DBにある、1次フィルターを通った記事を、ローカルLLM (Ollama) で判定し直す。

判定基準や判定方式を変えたあとに、前の方式で判定した記事を今の方式にそろえるために使う。
方式が混ざらないよう、ローカルLLMに届かなければAPIは使わずに止める。
判定し直したあと、新しく関係ありになった記事のURLを展開し、news.json を書き出し直す。

使い方: uv run src/rejudge.py
"""

import asyncio
import sys

from dotenv import load_dotenv

import local_llm
from console import use_utf8_console
from database import get_primary_passed_articles, initialize_database, update_judgments
from main import export_json_files, resolve_pending_existing_urls

use_utf8_console()
load_dotenv()


async def rejudge() -> int:
    initialize_database()
    articles = get_primary_passed_articles()
    if not articles:
        print("1次フィルターを通った記事がDBにありません。")
        return 0

    url, model = local_llm.base_url(), local_llm.model_name()
    if not await local_llm.is_available(url, model):
        print(f"ローカルLLM ({model} @ {url}) に届かないため、判定し直さずに終わります。")
        return 1

    judged = await local_llm.run_local_filter_async(articles, url, model)
    succeeded = [a for a in judged if not a["llm_failed"]]
    update_judgments(succeeded)
    print(f"{len(succeeded)} / {len(judged)} 件を判定し直しました。関係ある: {sum(a['is_related'] for a in succeeded)} 件")
    if len(succeeded) < len(judged):
        print(f"※ {len(judged) - len(succeeded)} 件は判定に失敗したため、前の判定のままです。")

    await resolve_pending_existing_urls()
    export_json_files()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(rejudge()))
