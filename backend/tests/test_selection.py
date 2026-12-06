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
