#!/usr/bin/env bash
# Publish the current commit to the same branch on the existing GitHub remote.
set -euo pipefail
cd "$(dirname "$0")"
branch="$(git branch --show-current)"
if [[ -z "$branch" || $# != 0 ]]; then
  echo "Hãy chọn nhánh cần đẩy và chạy lại không kèm tên kho." >&2
  exit 1
fi
if [[ -n "$(git status --porcelain)" ]]; then
  echo "Còn thay đổi chưa commit. Kiểm tra git status, loại dữ liệu riêng rồi commit bản muốn phát hành." >&2
  exit 1
fi
remote="$(git remote get-url --push origin)"
case "$remote" in
  https://github.com/*|git@github.com:*|ssh://git@github.com/*) ;;
  *) echo "Hãy kiểm tra địa chỉ GitHub của origin." >&2; exit 1 ;;
esac
git push --set-upstream origin "HEAD:refs/heads/$branch"
echo "Đã đẩy commit hiện tại lên nhánh $branch của origin."
