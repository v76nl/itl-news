#!/usr/bin/env bash
# 部のPC (Ollama のあるPC) で、cron から1日1回動かす入口。
# ニュースを集めて判定し、できた news.json を news-data ブランチに上げ、新しく選ばれた記事を Discord に投稿する。
# GitHub Actions (.github/workflows/pages.yml) がそれを取り込み、一覧とサイネージの画面を GitHub Pages に配信する
#
# 例 (crontab -e): 0 4 * * * /path/to/itl-news/backend/daily_run.sh >> /path/to/daily_run.log 2>&1
set -euo pipefail

cd "$(dirname "$0")"
# commit-tree には名前が要るため、PCの git 設定がなくても動くようにする
export GIT_AUTHOR_NAME="${GIT_AUTHOR_NAME:-itl-news}"
export GIT_AUTHOR_EMAIL="${GIT_AUTHOR_EMAIL:-itl-news@users.noreply.github.com}"
export GIT_COMMITTER_NAME="$GIT_AUTHOR_NAME" GIT_COMMITTER_EMAIL="$GIT_AUTHOR_EMAIL"
UV="${UV:-$(command -v uv || echo "$HOME/.local/bin/uv")}"

echo "===== $(date '+%F %T') ====="
git pull --ff-only --quiet
"$UV" run --frozen src/main.py

# 作業ツリーやブランチを切り替えずに、news.json (直近の記事) と news-archive.json (全期間の記事) だけを1コミットにして上げる。
# 毎回1コミットで上書きするため、コミットの履歴はたまらない。過去の記事は news-archive.json に残る
tree=$(for file in news-archive.json news.json; do
  printf '100644 blob %s\t%s\n' "$(git hash-object -w "$file")" "$file"
done | git mktree)
commit=$(git commit-tree "$tree" -m "data: news.json を更新 ($(date '+%F %T'))")
git push --force --quiet origin "$commit:refs/heads/news-data"
echo "news-data ブランチに news.json と news-archive.json を上げました"

# 投稿に失敗しても、news.json の更新は済んでいるので止めない (投稿していない記事は次回に回る)
"$UV" run --frozen src/notify_discord.py || echo "Discord への投稿に失敗しました"
