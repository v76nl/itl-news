from datetime import datetime, timedelta, timezone

import selection


def test_pick_articles_sorts_by_recommend_score_and_drops_similar_headlines():
    def article(headline, recommend_score, pub_date="Sat, 05 Dec 2026 01:00:00 GMT"):
        return {"rss_url": headline, "url": "u", "headline": headline, "source": "S", "pub_date": pub_date, "recommend_score": recommend_score}

    picked = selection.pick_articles([
        article("新しいけれど関わりの薄い勉強会の告知", 2.0, "Sat, 05 Dec 2026 05:00:00 GMT"),
        article("スコアがまだ付いていない新しい記事", None, "Sat, 05 Dec 2026 06:00:00 GMT"),
        article("109シネマズ、不正アクセスで全館休館 170万件漏えいか", 5.0),
        article("109シネマズ 不正アクセス影響で全劇場を休館 会員情報約170万件漏えいの可能性", 4.9),
        article("佐川急便、5千万件超が流出か 個人情報、不正アクセスで", 4.9),
    ])
    assert [a["headline"] for a in picked] == [
        "109シネマズ、不正アクセスで全館休館 170万件漏えいか",
        "佐川急便、5千万件超が流出か 個人情報、不正アクセスで",
        "新しいけれど関わりの薄い勉強会の告知",
        "スコアがまだ付いていない新しい記事",
    ]


def test_is_similar_needs_long_enough_headlines():
    assert not selection.is_similar("古い記事", "新しい記事")
    assert selection.is_similar("記事", "記事")


def test_pick_articles_limits_security_articles_in_top():
    def article(headline, recommend_score):
        return {"rss_url": headline, "url": "u", "headline": headline, "source": "S", "pub_date": "Sat, 05 Dec 2026 01:00:00 GMT", "recommend_score": recommend_score}

    security = [article(h, 5.0) for h in [
        "家事代行のベアーズ、18万3886人の情報漏えい",
        "CIA・FBI・米農務省へのサイバー攻撃、中国系ハッカー関与か",
        "110自治体、防災メールを停止 不正アクセスで",
        "ダークウェブ上に楽天会員情報が流出か メアドや氏名",
        "タイ大手病院グループにランサムウェア、患者のカルテ停止",
    ]]
    others = [article(h, 4.0 - i * 0.1) for i, h in enumerate([
        "AI活用へ規制総点検、政府が法令1.6万件を見直し",
        "YouTube 完全にAIでつくられた楽曲を収益分配の対象外に",
        "デジタル庁、ステーブルコインで給付金を検討",
        "オープン型AIの規制に反対 MSとエヌビディアが書簡",
        "人間証明の実用化進む AI悪用の成り済ましに対抗",
        "OpenAIとAnthropic、2027年前半に耐量子暗号へ移行",
        "HuaweiのAIチップ、米輸出規制下でAscend戦略を加速",
        "英MI6長官、AIの再帰的自己改善が目前と警告",
        "韓国金融監督院、貸付仲介サイトの登録証偽造を摘発",
        "量子コンピューターの脅威に揺れる暗号資産市場",
    ])]
    picked = selection.pick_articles(security + others)

    top = picked[:selection.MAX_LISTED]
    assert [a["headline"] for a in top] == [a["headline"] for a in security[:3] + others[:7]]
    assert [a["headline"] for a in picked[selection.MAX_LISTED:]] == [a["headline"] for a in security[3:] + others[7:]]


def test_is_security():
    assert selection.is_security("ローソン215万件の情報漏えい 不正アクセス、第一興商も")
    assert selection.is_security("韓国でもサイバー攻撃多発 金融機関狙い、AI悪用か")
    assert not selection.is_security("AI活用へ「規制」総点検＝政府、法令1．6万件")


def test_spread_security_keeps_security_articles_apart():
    def article(headline):
        return {"headline": headline}

    ordered = selection._spread_security([article(h) for h in [
        "ベアーズの情報漏えい", "防災メールに不正アクセス", "楽天会員情報が流出か", "AI規制の総点検", "デジタル庁が給付金を検討",
    ]])
    assert [a["headline"] for a in ordered] == [
        "ベアーズの情報漏えい", "AI規制の総点検", "防災メールに不正アクセス", "デジタル庁が給付金を検討", "楽天会員情報が流出か",
    ]


def distinct_headline(i):
    """ほかの見出しと文字が重ならず、似た見出しとして除かれない見出し。"""
    return "".join(chr(0x4E00 + i * 16 + k) for k in range(12))


def test_pick_for_signage_uses_recent_articles():
    now = datetime(2026, 12, 11, 0, 0, tzinfo=timezone.utc)

    def article(headline, hours_ago, recommend_score):
        published = (now - timedelta(hours=hours_ago)).strftime("%a, %d %b %Y %H:%M:%S GMT")
        return {"headline": headline, "pub_date": published, "recommend_score": recommend_score}

    recent = [article(distinct_headline(i), i, 3.0 + i / 100) for i in range(selection.SIGNAGE_COUNT + 5)]
    old = article("3日前のおすすめ度の高い記事", 72, 5.0)
    picked = selection.pick_for_signage(recent + [old], now=now)
    assert len(picked) == selection.SIGNAGE_COUNT
    assert old["headline"] not in [a["headline"] for a in picked]
    assert picked[0]["headline"] == recent[-1]["headline"]


def test_pick_for_signage_falls_back_to_newest_when_few_recent():
    now = datetime(2026, 12, 11, 0, 0, tzinfo=timezone.utc)
    articles = [
        {"headline": distinct_headline(i), "pub_date": (now - timedelta(days=3, hours=i)).strftime("%a, %d %b %Y %H:%M:%S GMT"), "recommend_score": 3.0}
        for i in range(selection.SIGNAGE_COUNT + 5)
    ]
    picked = selection.pick_for_signage(articles, now=now)
    assert {a["headline"] for a in picked} == {a["headline"] for a in articles[:selection.SIGNAGE_COUNT]}


def test_same_event_drops_paraphrases_only_from_top():
    def article(i, headline, score):
        return {"rss_url": f"u{i}", "url": "u", "headline": headline, "source": "S", "pub_date": "Sat, 05 Dec 2026 01:00:00 GMT", "recommend_score": score}

    articles = [
        article(1, "マイクロソフト、AIの安全を守る法整備を政府に要請", 5.0),
        article(2, "米MS社長「AIの規制は日常の安全基準より緩い」ルール作り訴え", 4.9),
        article(3, "CIA、米AI企業と脅威情報を共有へ", 4.8),
    ]
    verdicts = {("u1", "u2"): 0.9, ("u1", "u3"): 0.1}
    asked = []
    same_event = selection.same_event_from(verdicts, on_unknown=lambda a, b: asked.append((a["rss_url"], b["rss_url"])))
    picked = selection.pick_articles(articles, same_event)
    assert [a["rss_url"] for a in picked] == ["u1", "u3"]
    assert asked == []


def test_same_event_treats_unknown_pairs_as_different_and_reports_them():
    a = {"rss_url": "b"}
    b = {"rss_url": "a"}
    asked = []
    same_event = selection.same_event_from({}, on_unknown=lambda x, y: asked.append(selection.event_pair(x, y)))
    assert not same_event(a, b)
    assert asked == [("a", "b")]


def test_same_event_is_not_asked_for_security_articles_over_the_limit():
    def article(i, headline):
        return {"rss_url": f"u{i}", "url": "u", "headline": headline, "source": "S", "pub_date": "Sat, 05 Dec 2026 01:00:00 GMT", "recommend_score": 5.0 - i / 100}

    leaks = [article(i, distinct_headline(i) + "で不正アクセス") for i in range(selection.MAX_SECURITY_LISTED + 1)]
    asked = []
    same_event = selection.same_event_from({}, on_unknown=lambda x, y: asked.append(x["rss_url"]))
    selection.pick_articles(leaks, same_event)
    assert f"u{selection.MAX_SECURITY_LISTED}" not in asked
