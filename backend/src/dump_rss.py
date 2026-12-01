import argparse
import csv
import json
import os
import sys

# Windowsでのエンコーディングエラー対策
if sys.platform.startswith('win'):
    try:
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    except AttributeError:
        pass

from rss import fetch_rss_articles

FIELDS = ["title", "url", "pub_date"]


def write_jsonl(articles, path):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for article in articles:
            f.write(json.dumps({k: article.get(k) for k in FIELDS}, ensure_ascii=False) + "\n")


def write_csv(articles, path):
    # Excelで文字化けしないようBOM付きUTF-8で書き出す
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(articles)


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

    tmp_path = f"{output_path}.tmp"
    if args.format == "csv":
        write_csv(articles, tmp_path)
    else:
        write_jsonl(articles, tmp_path)
    os.replace(tmp_path, output_path)

    size_kb = os.path.getsize(output_path) / 1024
    print(f"{len(articles)} 件を {output_path} に書き出しました ({size_kb:.1f} KB)")


if __name__ == "__main__":
    main()
