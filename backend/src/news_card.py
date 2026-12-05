"""その日のニュースを1枚の画像 (PNG) にまとめる。Discord の投稿に付ける。

画面の一覧 (frontend/src/list.css) と同じく、白地に黒と赤 (#e83421) の1色だけを使う。
縦長 (4:5) にして、スマホの Discord でも文字が読める大きさで表示されるようにする。
Instagram の投稿も 4:5 なので、週1のまとめにも使い回せる。

使い方 (DB の最近の記事で画像だけを作って確かめる):
    uv run src/news_card.py out.png
"""

import io
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import budoux
from PIL import Image, ImageDraw, ImageFont

JST = timezone(timedelta(hours=9))
WEEKDAYS_JA = "月火水木金土日"

WIDTH, HEIGHT = 1080, 1350
MARGIN = 88
ACCENT = (232, 52, 33)
INK = (17, 17, 17)
MUTED = (107, 107, 107)
HAIRLINE = (229, 229, 229)
WHITE = (255, 255, 255)

# 画像に載せる記事の数の上限。見出しが長いと、入る分だけになる
MAX_CARD_ITEMS = 5
HEADLINE_SIZE = 42
HEADLINE_LEADING = 1.4
HEADLINE_MAX_LINES = 2
META_SIZE = 27
META_GAP = 20
ITEM_PADDING = 32

# 部のPC (Ubuntu) と手元の Windows で見つかる日本語フォント。上から順に探す
_FONT_FILES = [
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"),
    ("C:/Windows/Fonts/NotoSansJP-VF.ttf", "C:/Windows/Fonts/NotoSansJP-VF.ttf"),
]

FontLoader = Callable[[int, bool], ImageFont.FreeTypeFont]

_parser = budoux.load_default_japanese_parser()


def find_fonts() -> Optional[FontLoader]:
    """日本語フォントを探し、(大きさ, 太字か) からフォントを返す関数を返す。見つからなければ None。"""
    for regular, bold in _FONT_FILES:
        if not (Path(regular).exists() and Path(bold).exists()):
            continue

        def load(size: int, is_bold: bool, regular: str = regular, bold: str = bold) -> ImageFont.FreeTypeFont:
            font = ImageFont.truetype(bold if is_bold else regular, size)
            # 可変フォント (Windows の Noto Sans JP) は太さを軸で指定する
            if regular == bold:
                font.set_variation_by_axes([700 if is_bold else 400])
            return font

        return load
    return None


def wrap(text: str, font: ImageFont.FreeTypeFont, width: int, max_lines: int) -> List[str]:
    """文節の切れ目で折り返す。入りきらない分は最後の行を「…」で切る。"""
    lines: List[str] = []
    line = ""
    for phrase in _parser.parse(text):
        if font.getlength(line + phrase) <= width:
            line += phrase
            continue
        if line:
            lines.append(line)
        line = ""
        # 1つの文節が1行に入らないときは、文字の単位で折り返す
        for char in phrase:
            if font.getlength(line + char) > width:
                lines.append(line)
                line = ""
            line += char
    if line:
        lines.append(line)

    if len(lines) <= max_lines:
        return lines
    last = lines[max_lines - 1]
    while last and font.getlength(last + "…") > width:
        last = last[:-1]
    return lines[: max_lines - 1] + [last + "…"]


@dataclass
class _Item:
    lines: List[str]
    meta: str
    height: int


def _layout_items(articles: List[Dict[str, Any]], fonts: FontLoader, available: int) -> List[_Item]:
    headline_font = fonts(HEADLINE_SIZE, True)
    line_height = round(HEADLINE_SIZE * HEADLINE_LEADING)
    items: List[_Item] = []
    used = 0
    for article in articles[:MAX_CARD_ITEMS]:
        lines = wrap(article["headline"], headline_font, WIDTH - MARGIN * 2, HEADLINE_MAX_LINES)
        time = article["published"].astimezone(JST).strftime("%H:%M") if article.get("published") else ""
        meta = " ・ ".join(text for text in (article.get("source") or "", time) if text)
        height = ITEM_PADDING * 2 + HEADLINE_SIZE + line_height * (len(lines) - 1) + META_GAP + META_SIZE
        if used + height > available:
            break
        items.append(_Item(lines, meta, height))
        used += height
    return items


def render_card(articles: List[Dict[str, Any]], now: datetime, fonts: FontLoader) -> bytes:
    """記事 (新しい順に並べたもの。headline・source・published を使う) から PNG を作る。"""
    image = Image.new("RGB", (WIDTH, HEIGHT), WHITE)
    draw = ImageDraw.Draw(image)

    # 一覧の画面と同じ、右上の赤い円
    radius = 230
    cx, cy = WIDTH - 20, 10
    draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=ACCENT)

    mark_font = fonts(38, True)
    draw.text((MARGIN, 112), "iTL", font=mark_font, fill=ACCENT, anchor="ls")
    draw.text((MARGIN + mark_font.getlength("iTL "), 112), "News", font=mark_font, fill=INK, anchor="ls")

    local_now = now.astimezone(JST)
    date_font = fonts(76, True)
    draw.text((MARGIN, 236), f"{local_now.month}月{local_now.day}日 ({WEEKDAYS_JA[local_now.weekday()]})", font=date_font, fill=INK, anchor="ls")
    sub_font = fonts(30, False)
    draw.text((MARGIN, 288), f"AIが選んだ {len(articles)} 件のニュース", font=sub_font, fill=MUTED, anchor="ls")

    list_top = 340
    footer_top = HEIGHT - 130
    items = _layout_items(articles, fonts, footer_top - list_top)

    headline_font = fonts(HEADLINE_SIZE, True)
    meta_font = fonts(META_SIZE, False)
    line_height = round(HEADLINE_SIZE * HEADLINE_LEADING)
    y = list_top
    draw.line((MARGIN, y, WIDTH - MARGIN, y), fill=INK, width=3)
    for index, item in enumerate(items):
        baseline = y + ITEM_PADDING + HEADLINE_SIZE
        for line in item.lines:
            draw.text((MARGIN, baseline), line, font=headline_font, fill=INK, anchor="ls")
            baseline += line_height
        draw.text((MARGIN, baseline - line_height + META_GAP + META_SIZE), item.meta, font=meta_font, fill=MUTED, anchor="ls")
        y += item.height
        if index < len(items) - 1:
            draw.line((MARGIN, y, WIDTH - MARGIN, y), fill=HAIRLINE, width=2)

    footer_font = fonts(30, False)
    rest = len(articles) - len(items)
    footer = f"ほか {rest} 件は一覧で" if rest > 0 else "一覧で記事を読めます"
    draw.line((MARGIN, footer_top, WIDTH - MARGIN, footer_top), fill=INK, width=3)
    draw.text((MARGIN, footer_top + 68), footer, font=footer_font, fill=INK, anchor="ls")
    draw.text((WIDTH - MARGIN, footer_top + 68), "AIの判定には誤りもあります", font=footer_font, fill=MUTED, anchor="rs")

    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def main(argv: List[str]) -> int:
    from console import use_utf8_console
    from database import get_related_articles_for_discord, initialize_database
    from notify_discord import pick_articles

    use_utf8_console()
    if len(argv) != 1:
        print("使い方: uv run src/news_card.py 出力先.png")
        return 2
    fonts = find_fonts()
    if fonts is None:
        print("日本語フォントが見つからないため、画像を作れません。")
        return 1
    initialize_database()
    articles = pick_articles(get_related_articles_for_discord(within_hours=None, unposted_only=False))
    Path(argv[0]).write_bytes(render_card(articles, datetime.now(timezone.utc), fonts))
    print(f"画像を作りました: {argv[0]} ({len(articles)} 件)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
