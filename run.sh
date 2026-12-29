#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export PYTHONUTF8=1
export UV_CACHE_DIR="${UV_CACHE_DIR:-$PWD/.runtime/uv-cache}"
export UV_PYTHON_INSTALL_DIR="${UV_PYTHON_INSTALL_DIR:-$PWD/.runtime/python}"
export UV_LINK_MODE="${UV_LINK_MODE:-copy}"
export NOVACUT_UV="$PWD/.runtime/bin/uv"

bootstrap_uv() {
  if [[ -x "$NOVACUT_UV" ]]; then return; fi
  if command -v uv >/dev/null; then NOVACUT_UV="$(command -v uv)"; return; fi
  case "$(uname -s)-$(uname -m)" in
    Darwin-arm64) target=aarch64-apple-darwin; digest=9f29a3f22aff771cb5695eb5e3f77e359177e6d09ea0278b0aa3928ec6b63fb1 ;;
    Darwin-x86_64) target=x86_64-apple-darwin; digest=07fdb9ee2c47f75a690aa112499a47795d16f4d4c6003e1fb039d129a7f75f45 ;;
    Linux-x86_64) target=x86_64-unknown-linux-gnu; digest=5ef099434875a9c9178db4c6d058b829f9b0619aaf9258ee38dec848acc216b9 ;;
    Linux-aarch64) target=aarch64-unknown-linux-gnu; digest=8c02faed8eca1fba99194a9ee56c4795ff78d894bb28559cc2898257d7a88fef ;;
    *) echo "Chưa có bộ cài tự động cho hệ thống này. Hãy cài uv và Python 3.12." >&2; exit 1 ;;
  esac
  echo "Đang tải trình cài uv cho ${target}…"
  mkdir -p .runtime/bin
  stage="$(mktemp -d .runtime/uv-download.XXXXXXXX)"
  trap 'rm -rf -- "$stage"' EXIT
  url="https://github.com/astral-sh/uv/releases/download/0.14.0/uv-$target.tar.gz"
  if command -v curl >/dev/null; then
    curl --proto '=https' --proto-redir '=https' -fLsS --retry 2 --connect-timeout 20 -o "$stage/uv.tar.gz" "$url"
  else
    wget --https-only -O "$stage/uv.tar.gz" "$url"
  fi
  if command -v sha256sum >/dev/null; then
    actual="$(sha256sum "$stage/uv.tar.gz")"
  else
    actual="$(shasum -a 256 "$stage/uv.tar.gz")"
  fi
  if [[ "${actual%% *}" != "$digest" ]]; then echo "Gói uv không khớp SHA-256. Hãy tải lại." >&2; exit 1; fi
  tar -xzf "$stage/uv.tar.gz" -C "$stage" "uv-$target/uv"
  mv "$stage/uv-$target/uv" "$NOVACUT_UV"
  rm -rf -- "$stage"
  trap - EXIT
}

bootstrap_uv
if [[ -x .venv/bin/python ]] && .venv/bin/python -c 'import sys; sys.exit(sys.version_info[:2] != (3,12))' 2>/dev/null; then
  exec .venv/bin/python launch.py "$@"
fi
echo "Đang chuẩn bị Python 3.12 cho NovaCut…"
exec "$NOVACUT_UV" run --quiet --no-config --no-project --python 3.12 launch.py "$@"
