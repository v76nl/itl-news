import sys


def use_utf8_console() -> None:
    """Windows のコンソール (既定は cp932) でも日本語の出力が失敗しないよう、標準出力と標準エラーを UTF-8 にする。"""
    if not sys.platform.startswith("win"):
        return
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except AttributeError:
            pass
