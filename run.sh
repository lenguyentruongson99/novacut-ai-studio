#!/usr/bin/env bash
set -e

cd "$(dirname "$0")"
PORT="${PORT:-8765}"
URL="http://127.0.0.1:${PORT}"

REQ_HASH="$(shasum -a 256 requirements.txt | awk '{print $1}')"
if [ ! -d ".venv" ]; then
  echo "⚙️ Đang khởi tạo môi trường ảo Python (.venv) và cài đặt thư viện..."
  python3 -m venv .venv
  .venv/bin/pip install --upgrade pip
  .venv/bin/pip install -r requirements.txt
  echo "${REQ_HASH}" > .venv/.req_sha256
elif [ ! -f ".venv/.req_sha256" ] || [ "$(cat .venv/.req_sha256 2>/dev/null)" != "${REQ_HASH}" ]; then
  echo "⚙️ Phát hiện cập nhật thư viện mới trong requirements.txt — đang đồng bộ nhanh..."
  .venv/bin/pip install -r requirements.txt
  echo "${REQ_HASH}" > .venv/.req_sha256
fi

if [ -s "workspace/u2net_models/models/u2netp/u2netp.onnx" ] && [ ! -s "$HOME/.u2net/u2netp.onnx" ]; then
  mkdir -p "$HOME/.u2net"
  cp "workspace/u2net_models/models/u2netp/u2netp.onnx" "$HOME/.u2net/u2netp.onnx" 2>/dev/null || true
elif [ ! -s "$HOME/.u2net/u2netp.onnx" ]; then
  mkdir -p "$HOME/.u2net"
  curl -fsSL --connect-timeout 8 --max-time 45 -o "$HOME/.u2net/u2netp.onnx" \
    "https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2netp.onnx" || true
fi

echo "=================================================================="
echo "  🎬 NovaCut AI Studio — Tổ Hợp Tải 4K • Dịch • TTS • Edit • Live"
echo "  🌐 Giao diện Web: ${URL}"
echo "=================================================================="

(sleep 1.5 && open "${URL}" 2>/dev/null || true) &

exec .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port "${PORT}"
