import csv

import pytest

import evaluate as ev

COMPARE_HEADER = ["ID", "媒体", "タイトル", "A", "B", "状態", "最終判断", "正解", "Aの備考", "Bの備考", "IDの確認"]


def write_rows(path, header, rows, encoding="utf-8"):
    with open(path, "w", encoding=encoding, newline="") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)
    return str(path)


def test_cohen_kappa_known_value():
    # 一致率 0.7、偶然の一致率 0.5 → κ = 0.4
    pairs = [("x", "x")] * 35 + [("y", "y")] * 35 + [("x", "y")] * 15 + [("y", "x")] * 15
    assert ev.cohen_kappa(pairs, ["x", "y"]) == pytest.approx(0.4)


def test_cohen_kappa_edge_cases():
    assert ev.cohen_kappa([], ["x"]) is None
    # 全員が同じラベルなら偶然の一致率も1になるため、完全一致は1とする
    assert ev.cohen_kappa([("x", "x")] * 3, ["x", "y"]) == 1.0


def test_auc_counts_ties_as_half():
    assert ev.auc_score([(0.9, 1), (0.1, 0)]) == 1.0
    assert ev.auc_score([(0.5, 1), (0.5, 0)]) == 0.5
    assert ev.auc_score([(1.0, 1), (1.0, 1)]) is None


def test_evaluate_metrics_and_errors():
    gold = {"1": 1, "2": 1, "3": 0, "4": 0, "5": 1}
    scores = {"1": 0.9, "2": 0.2, "3": 0.7, "4": 0.1}  # 5 は予測なし
    m = ev.evaluate(scores, gold, threshold=0.5)
    assert (m.n, m.positives) == (4, 2)
    assert m.accuracy == 0.5
    assert m.precision == 0.5 and m.recall == 0.5 and m.f1 == 0.5
    assert m.auc == 0.75
    assert sorted(e[0] for e in m.errors) == ["2", "3"]


def test_evaluate_without_positive_predictions():
    m = ev.evaluate({"1": 0.0, "2": 0.0}, {"1": 1, "2": 0}, threshold=0.5)
    assert m.precision is None and m.f1 is None and m.recall == 0.0


def test_evaluate_without_any_predictions():
    m = ev.evaluate({}, {"1": 1}, threshold=0.5)
    assert m.n == 0 and m.accuracy is None and m.auc is None


@pytest.mark.parametrize(
    "maybe_as, expected",
    [
        ("exclude", {"1": 1, "2": 0}),
        ("related", {"1": 1, "2": 0, "3": 1}),
        ("unrelated", {"1": 1, "2": 0, "3": 0}),
    ],
)
def test_binary_gold(maybe_as, expected):
    assert ev.binary_gold({"1": "関係ある", "2": "関係ない", "3": "微妙"}, maybe_as) == expected


def test_load_human_labels(tmp_path):
    path = write_rows(
        tmp_path / "compare.csv",
        COMPARE_HEADER,
        [
            ["1", "ITmedia", "記事1", "関係ある", "関係ある", "一致", "", "関係ある", "", "", ""],
            ["2", "NHK", "記事2", "関係ある", "微妙", "不一致", "微妙", "微妙", "", "迷った", ""],
            ["3", "NHK", "記事3", "関係ない", "", "未判定", "", "", "", "", ""],
            ["4", "NHK", "記事4", "重複", "関係ない", "未判定", "", "", "", "", "ずれ"],
            ["", "", "", "", "", "", "", "", "", "", ""],
        ],
        encoding="utf-8-sig",
    )
    labels = ev.load_human_labels(path)
    assert labels.judges == ("A", "B")
    assert labels.first == {"1": "関係ある", "2": "関係ある", "3": "関係ない"}
    assert labels.second == {"1": "関係ある", "2": "微妙", "4": "関係ない"}
    assert labels.gold == {"1": "関係ある", "2": "微妙"}
    assert labels.misaligned == ["4"]
    assert list(labels.titles) == ["1", "2", "3", "4"]


def test_read_prediction_csv(tmp_path):
    probs = write_rows(tmp_path / "p.csv", ["id", "token", "p_related", "coverage"], [["1", "Y", "0.9", "1"], ["2", "?", "", "0"]])
    assert ev.read_prediction_csv(probs) == {"1": 0.9}

    labels = write_rows(tmp_path / "l.csv", ["id", "title", "claude_label"], [["1", "t", "関係ある"], ["2", "t", "微妙"], ["3", "t", ""]])
    assert ev.read_prediction_csv(labels) == {"1": 1.0, "2": 0.5}

    bad = write_rows(tmp_path / "bad.csv", ["id", "score"], [["1", "1"]])
    with pytest.raises(ValueError):
        ev.read_prediction_csv(bad)


def test_main_end_to_end(tmp_path, monkeypatch, capsys):
    compare = write_rows(
        tmp_path / "compare.csv",
        COMPARE_HEADER,
        [
            ["1", "", "AIの記事", "関係ある", "関係ある", "一致", "", "関係ある", "", "", ""],
            ["2", "", "セールの記事", "関係ない", "関係ない", "一致", "", "関係ない", "", "", ""],
            ["3", "", "著作権の記事", "関係ある", "関係ない", "不一致", "関係ある", "関係ある", "", "", ""],
            ["4", "", "未判定の記事", "", "", "未判定", "", "", "", "", ""],
        ],
    )
    key_header = ["id", "title", "source", "url", "resolved_url", "pub_date", "primary_passed", "llm_judged", "llm_related", "llm_reason"]
    key = write_rows(
        tmp_path / "round_key.csv",
        key_header,
        [
            ["1", "AIの記事", "", "", "", "", "1", "1", "1", "AI"],
            ["2", "セールの記事", "", "", "", "", "0", "0", "", ""],
            ["3", "著作権の記事", "", "", "", "", "0", "0", "", ""],
            ["4", "未判定の記事", "", "", "", "", "1", "0", "", ""],
        ],
    )
    write_rows(tmp_path / "round_ollama_m1.csv", ["id", "token", "p_related", "coverage"], [["1", "Y", "0.99", "1"], ["2", "N", "0.01", "1"], ["3", "Y", "0.8", "1"], ["4", "N", "0.1", "1"]])
    write_rows(tmp_path / "round_gemini_gemini-2.5-flash-lite_itl.csv", ["id", "p_related", "llm_failed", "reason"], [["1", "1", "0", "r"], ["2", "", "1", "失敗"], ["3", "0", "0", "r"]])
    out = tmp_path / "eval.csv"

    monkeypatch.setattr("sys.argv", ["evaluate.py", compare, key, "--errors", "5", "-o", str(out)])
    ev.main()
    stdout = capsys.readouterr().out

    assert "一致率 0.667" in stdout
    assert "正解: 関係ある 2 / 関係ない 1 / 微妙 0 (除外) / 未確定 1 件" in stdout
    lines = {line.split()[0]: line.split() for line in stdout.splitlines() if line.startswith(("正規表現", "Gemini", "m1"))}
    # 方式名「正規表現 (1次)」は空白で2つに分かれるため、正解率・適合率・再現率は3〜5番目
    assert lines["正規表現"][3:6] == ["0.667", "1.000", "0.500"]
    assert lines["m1"][1:3] == ["3", "1.000"]
    # 判定に失敗した記事 (確率が空) は件数に入れない
    gemini_line = next(line for line in stdout.splitlines() if line.startswith("gemini-2.5-flash-lite (itl)"))
    assert gemini_line.split()[2:4] == ["2", "0.500"]
    assert "[3] 正解 関係ある / スコア 0.00  著作権の記事" in stdout

    with open(out, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    assert [r["正解"] for r in rows] == ["関係ある", "関係ない", "関係ある", ""]
    assert rows[0]["m1"] == "0.9900" and rows[1]["Gemini (DB)"] == ""
