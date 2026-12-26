#!/usr/bin/env bash
set -e

cd "$(dirname "$0")"
PORT="${PORT:-8765}"
URL="http://127.0.0.1:${PORT}"
RUNTIME_DIR="$(pwd)/.runtime"
UV_BIN="${RUNTIME_DIR}/bin/uv"

# ------------------------------------------------------------------------------
# 1. Tự chuẩn bị Python 3.12 riêng cho dự án (macOS chỉ có sẵn Python 3.9 quá cũ)
# ------------------------------------------------------------------------------
ensure_uv() {
  if [ -x "${UV_BIN}" ]; then
    return 0
  fi
  if command -v uv >/dev/null 2>&1; then
    mkdir -p "${RUNTIME_DIR}/bin"
    ln -sf "$(command -v uv)" "${UV_BIN}"
    return 0
  fi
  echo "⚙️ Đang tải bộ cài Python siêu tốc (uv) cho dự án..."
  mkdir -p "${RUNTIME_DIR}/bin"
  curl -LsSf https://astral.sh/uv/install.sh | \
    env UV_INSTALL_DIR="${RUNTIME_DIR}/bin" UV_NO_MODIFY_PATH=1 INSTALLER_NO_MODIFY_PATH=1 sh >/dev/null
}

REQ_HASH="$(shasum -a 256 requirements.txt | awk '{print $1}')"

if [ ! -x ".venv/bin/python" ] || ! .venv/bin/python -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
  echo "⚙️ Lần chạy đầu: đang cài Python 3.12 + toàn bộ thư viện (chỉ làm 1 lần, mất vài phút)..."
  ensure_uv
  export UV_PYTHON_INSTALL_DIR="${RUNTIME_DIR}/python"
  export UV_CACHE_DIR="${RUNTIME_DIR}/uv-cache"
  rm -rf .venv
  "${UV_BIN}" python install 3.12
  "${UV_BIN}" venv --python 3.12 .venv
  "${UV_BIN}" pip install --python .venv/bin/python -r requirements.txt
  echo "${REQ_HASH}" > .venv/.req_sha256
elif [ "$(cat .venv/.req_sha256 2>/dev/null)" != "${REQ_HASH}" ]; then
  echo "⚙️ Phát hiện thư viện mới trong requirements.txt — đang đồng bộ nhanh..."
  if [ -x "${UV_BIN}" ]; then
    UV_CACHE_DIR="${RUNTIME_DIR}/uv-cache" "${UV_BIN}" pip install --python .venv/bin/python -r requirements.txt
  else
    .venv/bin/python -m pip install -r requirements.txt
  fi
  echo "${REQ_HASH}" > .venv/.req_sha256
fi

# ------------------------------------------------------------------------------
# 2. Mô hình tách nền u2netp (đã kèm sẵn trong workspace/ hoặc tải dự phòng)
# ------------------------------------------------------------------------------
if [ -s "workspace/u2net_models/models/u2netp/u2netp.onnx" ] && [ ! -s "$HOME/.u2net/u2netp.onnx" ]; then
  mkdir -p "$HOME/.u2net"
  cp "workspace/u2net_models/models/u2netp/u2netp.onnx" "$HOME/.u2net/u2netp.onnx" 2>/dev/null || true
elif [ ! -s "$HOME/.u2net/u2netp.onnx" ]; then
  mkdir -p "$HOME/.u2net"
  curl -fsSL --connect-timeout 8 --max-time 45 -o "$HOME/.u2net/u2netp.onnx" \
    "https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2netp.onnx" || true
fi

if [ "${NOVACUT_SETUP_ONLY:-0}" = "1" ]; then
  echo "✅ Đã cài đặt xong. Lần sau chỉ cần chạy ./run.sh hoặc nhấp đúp Mo_NovaCut_AI_Studio.command"
  exit 0
fi

echo "=================================================================="
echo "  🎬 NovaCut AI Studio — Tổ Hợp Tải 4K • Dịch • TTS • Edit • Live"
echo "  🌐 Giao diện Web: ${URL}"
echo "=================================================================="

(sleep 2.5 && open "${URL}" 2>/dev/null || true) &

exec .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port "${PORT}"
