import io
from datetime import datetime, timezone

import pytest
from PIL import Image

import news_card as nc

FONTS = nc.find_fonts()


def test_wrap_breaks_at_phrases_and_truncates():
    class Fixed:
        """1文字を幅1とみなすフォントの代わり。"""

        def getlength(self, text):
            return len(text)

    lines = nc.wrap("今日はとても良い天気です。明日は雨が降るでしょう。", Fixed(), 10, 2)
    assert len(lines) == 2
    assert all(len(line) <= 10 for line in lines)
    assert lines[-1].endswith("…")
    assert nc.wrap("短い見出し", Fixed(), 10, 2) == ["短い見出し"]


@pytest.mark.skipif(FONTS is None, reason="日本語フォントがない")
def test_render_card_makes_png():
    articles = [
        {"headline": f"見出し{i}が長くなっても二行までに収まるよう、文節の切れ目で折り返して表示する", "source": "ITmedia", "published": None}
        for i in range(8)
    ]
    image = Image.open(io.BytesIO(nc.render_card(articles, datetime(2026, 12, 6, tzinfo=timezone.utc), FONTS)))
    assert image.size == (nc.WIDTH, nc.HEIGHT)
    assert nc.LOGO_PATH.exists()
    # 左上のブランドロゴ領域に黒背景が描画されている
    assert image.getpixel((nc.MARGIN + 2, 112 - nc.LOGO_SIZE + 8)) == (0, 0, 0)
