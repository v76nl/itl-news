import argparse
import csv
import math
import time
from typing import Dict, List, Optional

import httpx

from console import use_utf8_console
from itl_criteria import ITL_CRITERIA

use_utf8_console()

DEFAULT_BASE_URL = "http://localhost:11434"

# 文章を生成させず、最初の1トークンの確率だけを読む
SYSTEM_PROMPT = f"""あなたはニュースの分類器です。{ITL_CRITERIA}

関係あれば Y、関係なければ N の1文字だけで答えてください。"""


def judge(client: httpx.Client, base_url: str, model: str, title: str) -> Dict[str, Optional[float]]:
    """1件のタイトルを判定し、Y と N の出力確率から「関係ある」の確率を返す。"""
    response = client.post(f"{base_url}/api/chat", json={
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": title},
        ],
        "stream": False,
        "think": False,
        "logprobs": True,
        "top_logprobs": 20,
        "keep_alive": "5m",
        "options": {"temperature": 0, "num_predict": 1},
    })
    response.raise_for_status()
    data = response.json()
    first = (data.get("logprobs") or [{}])[0]
    candidates = first.get("top_logprobs") or []
    p_yes = sum(math.exp(c["logprob"]) for c in candidates if c["token"].strip().upper() == "Y")
    p_no = sum(math.exp(c["logprob"]) for c in candidates if c["token"].strip().upper() == "N")
    covered = p_yes + p_no
    return {
        "token": first.get("token", data.get("message", {}).get("content", "")),
        "p_related": p_yes / covered if covered > 0 else None,
        "coverage": covered,
    }


def main():
    parser = argparse.ArgumentParser(description="Ollama のローカルLLMで、照合用CSVの記事タイトルをiTLとの関連で判定する")
    parser.add_argument("key_csv", help="export_annotation.py が書き出した照合用CSV (_key.csv)")
    parser.add_argument("--model", action="append", required=True, help="Ollama のモデル名 (複数指定可)")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help=f"Ollama の URL (デフォルト: {DEFAULT_BASE_URL})")
    parser.add_argument("--limit", type=int, help="先頭から指定件数だけ判定する (動作確認用)")
    args = parser.parse_args()

    with open(args.key_csv, encoding="utf-8") as f:
        rows: List[Dict[str, str]] = list(csv.DictReader(f))
    if args.limit:
        rows = rows[:args.limit]

    prefix = args.key_csv.removesuffix("_key.csv")
    with httpx.Client(timeout=120.0) as client:
        for model in args.model:
            out_path = f"{prefix}_ollama_{model.replace(':', '-')}.csv"
            started = time.monotonic()
            results = []
            for i, row in enumerate(rows, start=1):
                result = judge(client, args.base_url, model, row["title"])
                results.append({"id": row["id"], **result})
                if i % 100 == 0:
                    print(f"{model}: {i} / {len(rows)} 件")
            elapsed = time.monotonic() - started
            with open(out_path, "w", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=["id", "token", "p_related", "coverage"])
                writer.writeheader()
                writer.writerows(results)
            print(f"{model}: {len(rows)} 件を {elapsed:.0f} 秒で判定 (1件あたり {elapsed / len(rows):.2f} 秒) -> {out_path}")
            # GPUを他の処理と共有している場合に備え、終わったモデルはすぐVRAMから外す
            client.post(f"{args.base_url}/api/generate", json={"model": model, "keep_alive": 0})


if __name__ == "__main__":
    main()
