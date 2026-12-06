"""読むのは学部の学生なので、日時は日本時間で出す (部のPCの設定によらないよう固定する)。

Discord の投稿 (notify_discord.py) と、まとめの画像 (news_card.py) で同じ書き方にそろえる。
"""

from datetime import datetime, timedelta, timezone
from typing import Optional

JST = timezone(timedelta(hours=9))
WEEKDAYS_JA = "月火水木金土日"


def format_date(moment: datetime) -> str:
    """「12月6日 (日)」の形にする。"""
    local = moment.astimezone(JST)
    return f"{local.month}月{local.day}日 ({WEEKDAYS_JA[local.weekday()]})"


def format_meta(source: str, published: Optional[datetime]) -> str:
    """見出しの下に出す「媒体名 ・ 時刻」。どちらかがなければ、あるほうだけにする。"""
    time = published.astimezone(JST).strftime("%H:%M") if published else ""
    return " ・ ".join(text for text in (source, time) if text)
