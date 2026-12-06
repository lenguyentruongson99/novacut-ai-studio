#!/usr/bin/env bash
# Nhấp đúp chuột vào tệp này trên macOS để mở ngay NovaCut AI Studio!
cd "$(dirname "$0")"
PORT="${PORT:-8765}"
URL="http://127.0.0.1:${PORT}"

if curl -fsS "${URL}/api/config" >/dev/null 2>&1; then
  echo "✅ NovaCut AI Studio đang hoạt động sẵn! Đang mở trình duyệt: ${URL}"
  open "${URL}"
  exit 0
fi

exec ./run.sh
