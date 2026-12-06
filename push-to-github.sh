#!/usr/bin/env bash
set -e

cd "$(dirname "$0")"
REPO_NAME="${1:-ai-video-super-studio}"

if [ -n "$GITHUB_TOKEN" ]; then
  echo "Đang tạo repository mới '${REPO_NAME}' trên GitHub qua API..."
  curl -sS -X POST "https://api.github.com/user/repos" \
    -H "Authorization: Bearer ${GITHUB_TOKEN}" \
    -H "Accept: application/vnd.github+json" \
    -d "{\"name\":\"${REPO_NAME}\",\"description\":\"All-in-One AI Video Super Studio: 4K Downloader, Multi-Lang Dubber & Subber, Delogo Video Editor, Veo 3 / Muse / Dancer Creator, 24/7 Livestream & Auto-Publisher\",\"private\":false}" >/dev/null || true
fi

USER_SSH=$(ssh -o BatchMode=yes -o StrictHostKeyChecking=no -T git@github.com 2>&1 | sed -n 's/.*Hi \([^!]*\)!.*/\1/p' || true)
GH_USER="${GITHUB_USER:-${USER_SSH:-lenguyentruongson99}}"

git remote remove origin 2>/dev/null || true
git remote add origin "git@github.com:${GH_USER}/${REPO_NAME}.git"
git branch -M main
git push -u origin main
echo "✅ Đã đẩy mã nguồn thành công lên: https://github.com/${GH_USER}/${REPO_NAME}"
