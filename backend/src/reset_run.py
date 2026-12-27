import asyncio
import os
import sys

from config import ARCHIVE_JSON_PATH, BACKEND_JSON_PATH, DB_PATH, FRONTEND_JSON_PATH
from console import use_utf8_console

use_utf8_console()


def remove_outputs():
    """既存のDBとJSONを削除する。DBを削除できなければ、古いデータで実行しないよう中断する。"""
    if os.path.exists(DB_PATH):
        print(f"既存のデータベースファイル ({DB_PATH}) を削除しています...")
        try:
            os.remove(DB_PATH)
            print("削除成功。")
        except Exception as e:
            print(f"データベースファイルの削除に失敗しました: {e}")
            sys.exit(1)

    for path in [BACKEND_JSON_PATH, ARCHIVE_JSON_PATH, FRONTEND_JSON_PATH]:
        if os.path.exists(path):
            print(f"既存の {path} を削除しています...")
            try:
                os.remove(path)
                print("削除成功。")
            except Exception as e:
                print(f"ファイルの削除に失敗しました ({path}): {e}")


def main():
    remove_outputs()

    print("メイン処理 (src/main.py) を実行します...")
    import main as pipeline  # 削除の後に読み込み、.env もこの時点で読む

    try:
        asyncio.run(pipeline.main())
    except KeyboardInterrupt:
        print("\nユーザーによって処理が中断されました。")
        sys.exit(1)


if __name__ == "__main__":
    main()
