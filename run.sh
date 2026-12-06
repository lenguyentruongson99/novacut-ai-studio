#!/usr/bin/env bash
set -e

cd "$(dirname "$0")"
PORT="${PORT:-8765}"
URL="http://127.0.0.1:${PORT}"

echo "============================================================"
echo "  🎬 BiliViet Studio AI — Dịch & Lồng Tiếng Video Bilibili"
echo "  🌐 Địa chỉ Web: ${URL}"
echo "============================================================"

# Tự động mở trình duyệt sau khi server khởi động 1.5 giây
(sleep 1.5 && open "${URL}" 2>/dev/null || true) &

exec .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port "${PORT}"
