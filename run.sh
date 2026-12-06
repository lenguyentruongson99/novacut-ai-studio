#!/usr/bin/env bash
set -e

cd "$(dirname "$0")"
PORT="${PORT:-8765}"
URL="http://127.0.0.1:${PORT}"

if [ ! -d ".venv" ]; then
  echo "⚙️ Đang khởi tạo môi trường ảo Python (.venv) và cài đặt thư viện..."
  python3 -m venv .venv
  .venv/bin/pip install --upgrade pip
  .venv/bin/pip install -r requirements.txt
fi

echo "=================================================================="
echo "  🎬 NovaCut AI Studio — Tổ Hợp Tải 4K • Dịch • TTS • Edit • Live"
echo "  🌐 Giao diện Web: ${URL}"
echo "=================================================================="

(sleep 1.5 && open "${URL}" 2>/dev/null || true) &

exec .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port "${PORT}"
