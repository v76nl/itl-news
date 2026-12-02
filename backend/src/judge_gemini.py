"""照合用CSVの記事タイトルを、2次フィルターと同じ仕組み (Gemini / OpenRouter) で判定し、判定方式の比較用にCSVへ書き出す。"""

import argparse
import asyncio
import csv
import os
from typing import Dict, List

from dotenv import load_dotenv

from console import use_utf8_console
from fileio import write_csv
from filter import DEFAULT_GEMINI_MODEL, JSON_FORMAT_INSTRUCTIONS, SYSTEM_PROMPT, run_secondary_filter_async
from itl_criteria import ITL_CRITERIA

use_utf8_console()
load_dotenv()

ITL_SYSTEM_PROMPT = f"あなたはニュース記事を分類するAIです。{ITL_CRITERIA}\n\n" + JSON_FORMAT_INSTRUCTIONS

# current: 本番の2次フィルターの指示文 / itl: iTLの判定基準 (ローカルLLMと同じ基準)
PROMPTS = {"current": SYSTEM_PROMPT, "itl": ITL_SYSTEM_PROMPT}


RESULT_COLUMNS = ["id", "p_related", "llm_failed", "reason"]


def load_results(path: str) -> Dict[str, Dict[str, str]]:
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8", newline="") as f:
        return {r["id"]: r for r in csv.DictReader(f)}


def model_label() -> str:
    if os.environ.get("GEMINI_API_KEY"):
        return os.environ.get("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)
    return "openrouter"


def main():
    parser = argparse.ArgumentParser(description="照合用CSVの記事タイトルをGeminiで判定し、比較用のCSVを書き出す")
    parser.add_argument("key_csv", help="export_annotation.py が書き出した照合用CSV (_key.csv)")
    parser.add_argument("--prompt", action="append", choices=list(PROMPTS), help="使う指示文 (複数指定可。デフォルト: 両方)")
    parser.add_argument("--limit", type=int, help="先頭から指定件数だけ判定する (動作確認用)")
    args = parser.parse_args()

    with open(args.key_csv, encoding="utf-8-sig", newline="") as f:
        rows: List[Dict[str, str]] = list(csv.DictReader(f))
    if args.limit:
        rows = rows[: args.limit]

    prefix = args.key_csv.removesuffix("_key.csv")
    model = model_label()
    for prompt_name in args.prompt or list(PROMPTS):
        print(f"== 指示文: {prompt_name}")
        out_path = f"{prefix}_gemini_{model}_{prompt_name}.csv"
        # 無料枠は1日のリクエスト数が少ないため、前回の出力があれば判定できた記事は残し、失敗した記事だけを判定し直す
        results = load_results(out_path)
        pending = [r for r in rows if r["id"] not in results or results[r["id"]]["llm_failed"] == "1"]
        print(f"判定済み {len(rows) - len(pending)} 件 / これから判定 {len(pending)} 件")
        if pending:
            articles = [{"id": r["id"], "title": r["title"], "url": r["url"]} for r in pending]
            for a in asyncio.run(run_secondary_filter_async(articles, PROMPTS[prompt_name])):
                results[a["id"]] = {
                    "id": a["id"],
                    # 判定に失敗した記事は確率を空にし、評価の対象から外す
                    "p_related": "" if a["llm_failed"] else str(int(a["is_related"])),
                    "llm_failed": str(int(a["llm_failed"])),
                    "reason": a["reason"],
                }

        ordered = [results[r["id"]] for r in rows if r["id"] in results]
        write_csv(out_path, RESULT_COLUMNS, ordered)
        failed = sum(1 for r in ordered if r["llm_failed"] == "1")
        print(f"{len(ordered)} 件中 {len(ordered) - failed} 件を判定済み (失敗 {failed} 件) -> {out_path}")


if __name__ == "__main__":
    main()
