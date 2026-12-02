import argparse
import json
import os
import sys

from console import use_utf8_console
from fileio import atomic_write, write_csv
from rss import fetch_rss_articles

use_utf8_console()

FIELDS = ["title", "url", "pub_date", "description"]


def write_jsonl(articles, path):
    def write(f):
        for article in articles:
            f.write(json.dumps({k: article.get(k) for k in FIELDS}, ensure_ascii=False) + "\n")

    atomic_write(path, write, newline="\n")


def write_snapshot_csv(articles, path):
    # Excelで文字化けしないようBOM付きUTF-8で書き出す
    write_csv(path, FIELDS, articles, encoding="utf-8-sig", extrasaction="ignore")


def main():
    parser = argparse.ArgumentParser(
        description="RSSフィードを取得した時点の記事一覧をファイルに書き出す (DB・LLMには触れない)"
    )
    parser.add_argument("--format", choices=["jsonl", "csv"], default="jsonl", help="出力形式 (デフォルト: jsonl)")
    parser.add_argument("-o", "--output", help="出力先パス (デフォルト: rss_snapshot.<format>)")
    args = parser.parse_args()

    output_path = args.output or f"rss_snapshot.{args.format}"

    print("RSSフィードから記事を収集しています...")
    articles = fetch_rss_articles()
    if not articles:
        print("記事を取得できなかったため、ファイルは書き出しません。")
        sys.exit(1)

    if args.format == "csv":
        write_snapshot_csv(articles, output_path)
    else:
        write_jsonl(articles, output_path)

    size_kb = os.path.getsize(output_path) / 1024
    print(f"{len(articles)} 件を {output_path} に書き出しました ({size_kb:.1f} KB)")


if __name__ == "__main__":
    main()
