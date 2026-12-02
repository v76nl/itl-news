"""人手判定を正解として、判定者間の一致度と各判定方式の精度を出す。

入力
- 親ファイルの「比較」タブを CSV でダウンロードしたもの (ID・媒体・タイトル・判定者A・判定者B・状態・最終判断・正解 …)
- export_annotation.py の照合用CSV (_key.csv): 正規表現 (1次フィルター) と、DB にある Gemini の判定
- 同じ接頭辞の <接頭辞>_ollama_<モデル>.csv (judge_ollama.py の出力) と <接頭辞>_gemini_<モデル>_<指示文>.csv (judge_gemini.py の出力) は自動で読み込む
- そのほかの判定は --pred 名前=パス で足せる。CSV に id 列と、p_related 列 (確率) か *label 列 (関係ある/関係ない/微妙) が要る
"""

import argparse
import csv
import glob
import os
import unicodedata
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from console import use_utf8_console
from fileio import write_csv

use_utf8_console()

RELATED, UNRELATED, MAYBE = "関係ある", "関係ない", "微妙"
LABELS = [RELATED, UNRELATED, MAYBE]
LABEL_SCORE = {RELATED: 1.0, UNRELATED: 0.0, MAYBE: 0.5}

# 比較タブの列の位置。判定者の列の見出しは判定者のキー (A・B など) になるため、位置で読む
COMPARE_JUDGE_COLUMNS = (3, 4)

# 確率がこの範囲にある記事を「どちらとも言い切れない」とみなし、微妙の記事でどれだけ迷っているかを見る
MID_LOW, MID_HIGH = 0.2, 0.8


@dataclass
class HumanLabels:
    titles: Dict[str, str]
    judges: Tuple[str, str]
    first: Dict[str, str]  # ID -> 判定者1の判定 (未判定・重複は含めない)
    second: Dict[str, str]
    gold: Dict[str, str]  # ID -> 正解 (一致した判定か、3人目の最終判断)
    misaligned: List[str]  # 2人のファイルで行の並びがずれていた ID


@dataclass
class Metrics:
    n: int
    positives: int
    accuracy: Optional[float]  # 予測のある記事がなければ None
    precision: Optional[float]
    recall: Optional[float]
    f1: Optional[float]
    auc: Optional[float]
    errors: List[Tuple[str, float, str]]  # (ID, 予測スコア, 正解)


def load_human_labels(path: str) -> HumanLabels:
    """比較タブの CSV を読む。Google スプレッドシートの書き出しは BOM なしだが、Excel で保存し直した場合に備えて BOM も許す。"""
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    header, body = rows[0], rows[1:]
    col = {name: i for i, name in enumerate(header)}
    a_idx, b_idx = COMPARE_JUDGE_COLUMNS

    titles, first, second, gold, misaligned = {}, {}, {}, {}, []
    for row in body:
        row = row + [""] * (len(header) - len(row))
        article_id = row[col["ID"]].strip()
        if not article_id:
            continue
        titles[article_id] = row[col["タイトル"]]
        if row[a_idx] in LABELS:
            first[article_id] = row[a_idx]
        if row[b_idx] in LABELS:
            second[article_id] = row[b_idx]
        if row[col["正解"]] in LABELS:
            gold[article_id] = row[col["正解"]]
        if "IDの確認" in col and row[col["IDの確認"]].strip():
            misaligned.append(article_id)

    return HumanLabels(titles, (header[a_idx], header[b_idx]), first, second, gold, misaligned)


def cohen_kappa(pairs: List[Tuple[str, str]], labels: List[str]) -> Optional[float]:
    if not pairs:
        return None
    n = len(pairs)
    observed = sum(1 for a, b in pairs if a == b) / n
    expected = sum(
        (sum(1 for a, _ in pairs if a == label) / n) * (sum(1 for _, b in pairs if b == label) / n)
        for label in labels
    )
    if expected == 1:
        return 1.0 if observed == 1 else None
    return (observed - expected) / (1 - expected)


def auc_score(scored: List[Tuple[float, int]]) -> Optional[float]:
    """正例のスコアが負例を上回る組の割合 (同点は0.5)。順位だけを見るため、しきい値によらない。"""
    pos = [s for s, y in scored if y == 1]
    neg = [s for s, y in scored if y == 0]
    if not pos or not neg:
        return None
    wins = sum((p > q) + 0.5 * (p == q) for p in pos for q in neg)
    return wins / (len(pos) * len(neg))


def evaluate(scores: Dict[str, float], gold: Dict[str, int], threshold: float) -> Metrics:
    """gold は ID -> 1 (関係ある) / 0 (関係ない)。予測のない ID は数に入れない。"""
    ids = [i for i in gold if i in scores]
    tp = sum(1 for i in ids if gold[i] == 1 and scores[i] >= threshold)
    fp = sum(1 for i in ids if gold[i] == 0 and scores[i] >= threshold)
    fn = sum(1 for i in ids if gold[i] == 1 and scores[i] < threshold)
    tn = len(ids) - tp - fp - fn

    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = 2 * precision * recall / (precision + recall) if precision and recall else None
    errors = [
        (i, scores[i], RELATED if gold[i] else UNRELATED)
        for i in ids
        if (scores[i] >= threshold) != (gold[i] == 1)
    ]
    return Metrics(
        n=len(ids),
        positives=tp + fn,
        accuracy=(tp + tn) / len(ids) if ids else None,
        precision=precision,
        recall=recall,
        f1=f1,
        auc=auc_score([(scores[i], gold[i]) for i in ids]),
        errors=errors,
    )


def binary_gold(gold: Dict[str, str], maybe_as: str) -> Dict[str, int]:
    """微妙を除くか、関係ある・関係ないのどちらかに寄せて、2値の正解にする。"""
    result = {}
    for article_id, label in gold.items():
        if label == MAYBE:
            if maybe_as == "exclude":
                continue
            label = RELATED if maybe_as == "related" else UNRELATED
        result[article_id] = 1 if label == RELATED else 0
    return result


def read_prediction_csv(path: str) -> Dict[str, float]:
    """id 列と、p_related 列か *label 列を持つ CSV を、ID -> 「関係ある」のスコアにする。確率のない行は除く。"""
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fields = reader.fieldnames or []
        label_col = next((c for c in fields if c.endswith("label")), None)
        if "p_related" not in fields and label_col is None:
            raise ValueError(f"{path} に p_related 列も *label 列もありません")
        scores = {}
        for row in reader:
            if "p_related" in fields:
                if row["p_related"]:
                    scores[row["id"]] = float(row["p_related"])
            elif row[label_col] in LABEL_SCORE:
                scores[row["id"]] = LABEL_SCORE[row[label_col]]
    return scores


def load_key_methods(key_csv: str) -> Dict[str, Dict[str, float]]:
    """照合用CSVから、正規表現と DB 上の Gemini の判定を取り出す。Gemini は判定済みの記事だけ。"""
    with open(key_csv, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    regex = {r["id"]: float(r["primary_passed"]) for r in rows}
    gemini = {r["id"]: float(r["llm_related"]) for r in rows if r["llm_judged"] == "1" and r["llm_related"] != ""}
    return {"正規表現 (1次)": regex, "Gemini (DB)": gemini}


def find_predictions(key_csv: str) -> Dict[str, str]:
    """照合用CSVと同じ接頭辞の判定結果 (judge_ollama.py・judge_gemini.py の出力) を、表示名 -> パスで返す。"""
    prefix = key_csv.removesuffix("_key.csv")
    found = {}
    for path in sorted(glob.glob(f"{glob.escape(prefix)}_ollama_*.csv")):
        model = os.path.basename(path).removeprefix(os.path.basename(prefix) + "_ollama_").removesuffix(".csv")
        found[model] = path
    for path in sorted(glob.glob(f"{glob.escape(prefix)}_gemini_*.csv")):
        rest = os.path.basename(path).removeprefix(os.path.basename(prefix) + "_gemini_").removesuffix(".csv")
        model, _, prompt = rest.rpartition("_")
        found[f"{model} ({prompt})"] = path
    return found


def fmt(value: Optional[float]) -> str:
    return "-" if value is None else f"{value:.3f}"


def display_width(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def ljust(text: str, width: int) -> str:
    """全角文字を2文字分として左寄せする (表の列をそろえるため)。"""
    return text + " " * max(0, width - display_width(text))


def rjust(text: str, width: int) -> str:
    return " " * max(0, width - display_width(text)) + text


def print_agreement(labels: HumanLabels) -> None:
    a, b = labels.judges
    both = [i for i in labels.first if i in labels.second]
    pairs = [(labels.first[i], labels.second[i]) for i in both]
    print("## 判定者間の一致度")
    print(f"判定済み: {a} {len(labels.first)} 件 / {b} {len(labels.second)} 件 / 2人とも {len(both)} 件")
    if not pairs:
        print()
        return

    corner = f"行: {a} / 列: {b}"
    width = max(display_width(x) for x in [corner, *LABELS]) + 2
    print("\n" + ljust(corner, width) + "".join(rjust(x, 10) for x in LABELS))
    for row_label in LABELS:
        counts = [sum(1 for x, y in pairs if x == row_label and y == col_label) for col_label in LABELS]
        print(ljust(row_label, width) + "".join(rjust(str(c), 10) for c in counts))

    agreement = sum(1 for x, y in pairs if x == y) / len(pairs)
    print(f"\n一致率 {agreement:.3f} / Cohen の κ (3区分) {fmt(cohen_kappa(pairs, LABELS))}")
    clear = [(x, y) for x, y in pairs if MAYBE not in (x, y)]
    print(f"2人とも微妙以外を付けた {len(clear)} 件での κ (2区分) {fmt(cohen_kappa(clear, [RELATED, UNRELATED]))}")
    print()


def print_method_table(
    methods: Dict[str, Dict[str, float]],
    gold: Dict[str, int],
    maybe_ids: List[str],
    threshold: float,
) -> Dict[str, Metrics]:
    results = {}
    columns = ["件数", "正解率", "適合率", "再現率", "F1", "AUC", "微妙で中間"]
    name_width = max(display_width(name) for name in [*methods, "方式"]) + 2
    print(ljust("方式", name_width) + "".join(rjust(c, 12) for c in columns))
    for name, scores in methods.items():
        m = evaluate(scores, gold, threshold)
        results[name] = m
        maybe_scored = [scores[i] for i in maybe_ids if i in scores]
        mid = sum(1 for s in maybe_scored if MID_LOW <= s <= MID_HIGH) / len(maybe_scored) if maybe_scored else None
        values = [str(m.n), *(fmt(v) for v in (m.accuracy, m.precision, m.recall, m.f1, m.auc, mid))]
        print(ljust(name, name_width) + "".join(rjust(v, 12) for v in values))
    return results


def main():
    parser = argparse.ArgumentParser(description="人手判定を正解として、判定者間の一致度と各判定方式の精度を出す")
    parser.add_argument("compare_csv", help="親ファイルの「比較」タブを CSV でダウンロードしたもの")
    parser.add_argument("key_csv", help="export_annotation.py が書き出した照合用CSV (_key.csv)")
    parser.add_argument("--pred", action="append", default=[], metavar="名前=パス", help="ほかの判定の CSV を追加する (複数指定可)")
    parser.add_argument("--maybe-as", choices=["exclude", "related", "unrelated"], default="exclude", help="正解が微妙の記事の扱い (デフォルト: 除く)")
    parser.add_argument("--threshold", type=float, default=0.5, help="この確率以上を「関係ある」とみなす (デフォルト: 0.5)")
    parser.add_argument("--errors", type=int, default=0, metavar="N", help="方式ごとに、正解と食い違った記事を N 件まで表示する")
    parser.add_argument("-o", "--output", help="記事ごとに正解と各方式のスコアを並べた CSV を書き出す")
    args = parser.parse_args()

    labels = load_human_labels(args.compare_csv)
    if labels.misaligned:
        print(f"※ 2人のファイルで行の並びがずれている記事が {len(labels.misaligned)} 件あります (ID: {', '.join(labels.misaligned[:10])} …)。先に直してください。\n")

    print_agreement(labels)

    methods = load_key_methods(args.key_csv)
    for name, path in find_predictions(args.key_csv).items():
        methods[name] = read_prediction_csv(path)
    for spec in args.pred:
        name, sep, path = spec.partition("=")
        if not sep:
            parser.error(f"--pred は 名前=パス の形で指定してください: {spec}")
        methods[name] = read_prediction_csv(path)

    gold = binary_gold(labels.gold, args.maybe_as)
    counts = {label: sum(1 for v in labels.gold.values() if v == label) for label in LABELS}
    undecided = len(labels.titles) - len(labels.gold)
    maybe_note = {"exclude": "除外", "related": "関係あるに含める", "unrelated": "関係ないに含める"}[args.maybe_as]
    print("## 人手判定を正解とした各方式の精度")
    print(
        f"正解: 関係ある {counts[RELATED]} / 関係ない {counts[UNRELATED]} / 微妙 {counts[MAYBE]} ({maybe_note}) / 未確定 {undecided} 件。"
        f"しきい値 {args.threshold:g}"
    )
    print(f"「微妙で中間」は、正解が微妙の記事のうち確率が {MID_LOW:g}〜{MID_HIGH:g} だった割合\n")
    if not gold:
        print("正解が確定した記事がまだありません。")
        return

    maybe_ids = [i for i, v in labels.gold.items() if v == MAYBE]
    results = print_method_table(methods, gold, maybe_ids, args.threshold)

    if args.errors:
        for name, m in results.items():
            if not m.errors:
                continue
            print(f"\n### {name}: 正解と食い違った記事 ({len(m.errors)} 件)")
            # 確信を持って外したものから並べる
            for article_id, score, truth in sorted(m.errors, key=lambda e: -abs(e[1] - args.threshold))[: args.errors]:
                print(f"  [{article_id}] 正解 {truth} / スコア {score:.2f}  {labels.titles.get(article_id, '')}")

    if args.output:
        a, b = labels.judges
        fieldnames = ["id", "title", a, b, "正解", *methods]
        rows = [
            {
                "id": i,
                "title": labels.titles[i],
                a: labels.first.get(i, ""),
                b: labels.second.get(i, ""),
                "正解": labels.gold.get(i, ""),
                **{name: (f"{scores[i]:.4f}" if i in scores else "") for name, scores in methods.items()},
            }
            for i in labels.titles
        ]
        # Excel で開いても文字化けしないよう BOM を付ける
        write_csv(args.output, fieldnames, rows, encoding="utf-8-sig")
        print(f"\n記事ごとの比較を {args.output} に書き出しました。")


if __name__ == "__main__":
    main()
