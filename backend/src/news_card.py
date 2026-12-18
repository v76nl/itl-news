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
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import budoux
from PIL import Image, ImageDraw, ImageFont

from jst import format_date, format_meta

WIDTH, HEIGHT = 1080, 1350
MARGIN = 88
ACCENT = (232, 52, 33)
INK = (17, 17, 17)
MUTED = (107, 107, 107)
HAIRLINE = (229, 229, 229)
WHITE = (255, 255, 255)
LOGO_PATH = Path(__file__).resolve().parent / "assets" / "logo-dark.png"
LOGO_SIZE = 44
LOGO_GAP = 14

# 画像に載せる記事の数の上限。見出しが長いと、入る分だけになる
MAX_CARD_ITEMS = 5
HEADLINE_SIZE = 42
# 2行目以降の行送り (文字の大きさの1.4倍)
HEADLINE_LINE_HEIGHT = round(HEADLINE_SIZE * 1.4)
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
    items: List[_Item] = []
    used = 0
    for article in articles[:MAX_CARD_ITEMS]:
        lines = wrap(article["headline"], headline_font, WIDTH - MARGIN * 2, HEADLINE_MAX_LINES)
        meta = format_meta(article.get("source") or "", article.get("published"))
        height = ITEM_PADDING * 2 + HEADLINE_SIZE + HEADLINE_LINE_HEIGHT * (len(lines) - 1) + META_GAP + META_SIZE
        if used + height > available:
            break
        items.append(_Item(lines, meta, height))
        used += height
    return items


def _paste_brand_logo(image: Image.Image, x: int, baseline_y: int) -> int:
    """ブランドロゴを左上に貼り、続くテキストの開始 X 座標を返す。"""
    if not LOGO_PATH.exists():
        return x
    with Image.open(LOGO_PATH) as src:
        logo = src.convert("RGBA").resize((LOGO_SIZE, LOGO_SIZE), Image.Resampling.LANCZOS)
    y = baseline_y - LOGO_SIZE + 6
    image.paste(logo, (x, y), logo)
    return x + LOGO_SIZE + LOGO_GAP


def render_card(articles: List[Dict[str, Any]], now: datetime, fonts: FontLoader) -> bytes:
    """記事 (載せたい順に並べたもの。headline・source・published を使う) から PNG を作る。"""
    image = Image.new("RGB", (WIDTH, HEIGHT), WHITE)
    draw = ImageDraw.Draw(image)

    # 一覧の画面と同じ、右上の赤い円
    radius = 230
    cx, cy = WIDTH - 20, 10
    draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=ACCENT)

    mark_x = _paste_brand_logo(image, MARGIN, 112)
    mark_font = fonts(38, True)
    # ロゴと同じく、i だけを赤にする
    draw.text((mark_x, 112), "i", font=mark_font, fill=ACCENT, anchor="ls")
    draw.text((mark_x + mark_font.getlength("i"), 112), "TL News", font=mark_font, fill=INK, anchor="ls")

    date_font = fonts(76, True)
    draw.text((MARGIN, 236), format_date(now), font=date_font, fill=INK, anchor="ls")

    list_top = 292
    items = _layout_items(articles, fonts, HEIGHT - MARGIN // 2 - list_top)

    headline_font = fonts(HEADLINE_SIZE, True)
    meta_font = fonts(META_SIZE, False)
    y = list_top
    draw.line((MARGIN, y, WIDTH - MARGIN, y), fill=INK, width=3)
    for index, item in enumerate(items):
        baseline = y + ITEM_PADDING + HEADLINE_SIZE
        for line in item.lines:
            draw.text((MARGIN, baseline), line, font=headline_font, fill=INK, anchor="ls")
            baseline += HEADLINE_LINE_HEIGHT
        draw.text((MARGIN, baseline - HEADLINE_LINE_HEIGHT + META_GAP + META_SIZE), item.meta, font=meta_font, fill=MUTED, anchor="ls")
        y += item.height
        if index < len(items) - 1:
            draw.line((MARGIN, y, WIDTH - MARGIN, y), fill=HAIRLINE, width=2)

    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def main(argv: List[str]) -> int:
    from console import use_utf8_console
    from database import get_related_articles_for_discord, get_same_event_verdicts, initialize_database
    from selection import pick_articles, same_event_from

    use_utf8_console()
    if len(argv) != 1:
        print("使い方: uv run src/news_card.py 出力先.png")
        return 2
    fonts = find_fonts()
    if fonts is None:
        print("日本語フォントが見つからないため、画像を作れません。")
        return 1
    initialize_database()
    articles = pick_articles(get_related_articles_for_discord(within_hours=None, unposted_only=False), same_event_from(get_same_event_verdicts()))
    Path(argv[0]).write_bytes(render_card(articles, datetime.now(timezone.utc), fonts))
    print(f"画像を作りました: {argv[0]} ({len(articles)} 件)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
