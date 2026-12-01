from console import use_utf8_console
from database import get_filter_stats

use_utf8_console()


def check_database():
    try:
        stats = get_filter_stats()
    except Exception as e:
        print(f"データベースの確認中にエラーが発生しました: {e}")
        return

    if stats is None:
        print("エラー: articles テーブルが存在しません。先にメインスクリプトを実行してDBを初期化してください。")
        return

    print("=" * 60)
    print(" データベース統計情報")
    print("=" * 60)
    print(f" 全データ件数           : {stats['total']} 件")
    print(f" 1次フィルター通過件数  : {stats['word_passed']} 件 (ワードフィルター)")
    print(f" 2次フィルター通過件数  : {stats['ai_passed']} 件 (AIフィルター/最終情報関連記事)")
    print("=" * 60)
    print()


if __name__ == "__main__":
    check_database()
