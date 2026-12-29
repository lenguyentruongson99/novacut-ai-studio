"""Install and start the local NovaCut server from either desktop launcher."""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
PYTHON = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
HOST = "127.0.0.1"


def run_in_venv() -> None:
    args = [str(PYTHON), str(ROOT / "launch.py"), *sys.argv[1:]]
    if os.name == "nt":
        raise SystemExit(subprocess.call(args))
    os.execv(str(PYTHON), args)


def setup(repair: bool) -> None:
    local_uv = ROOT / ".runtime" / "bin" / ("uv.exe" if os.name == "nt" else "uv")
    uv = os.environ.get("NOVACUT_UV") or (str(local_uv) if local_uv.is_file() else shutil.which("uv"))
    if Path(sys.prefix).resolve() != VENV.resolve():
        if PYTHON.is_file():
            try:
                valid = subprocess.run([str(PYTHON), "-c", "import sys; sys.exit(sys.version_info[:2] != (3,12))"],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15).returncode == 0
            except OSError:
                valid = False
            if valid:
                return run_in_venv()
        if not uv:
            raise RuntimeError("Hãy dùng tệp khởi động của NovaCut để cài uv.")
        if VENV.exists():
            # Preserve an older, relocated or partially installed environment.
            backup = ROOT / ".runtime" / f"venv-backup-{time.time_ns()}"
            backup.parent.mkdir(parents=True, exist_ok=True)
            VENV.rename(backup)
            print(f"Đã giữ lại môi trường cũ tại {backup}.", flush=True)
        subprocess.run([uv, "venv", "--python", "3.12", str(VENV)], check=True)
        return run_in_venv()

    stamp = VENV / ".req_sha256"
    requirements = ROOT / "requirements.txt"
    digest = hashlib.sha256(requirements.read_bytes()).hexdigest()
    if repair or not stamp.exists() or stamp.read_text().strip() != digest:
        print("Đang cài thư viện cho NovaCut. Lần đầu có thể mất vài phút…", flush=True)
        command = ([uv, "pip", "install", "--python", sys.executable, "--only-binary", ":all:"] if uv
                   else [sys.executable, "-m", "pip", "install"])
        if repair:
            command.append("--reinstall" if uv else "--force-reinstall")
        stamp.unlink(missing_ok=True)
        subprocess.run([*command, "-r", str(requirements)], check=True)
        stamp.write_text(digest + "\n", encoding="ascii")


def port_candidates(port: str | None) -> range:
    if not port:
        return range(8765, 8775)
    if len(port) > 5 or not port.isascii() or not port.isdecimal() or not 1 <= int(port) <= 65535:
        raise ValueError("Cổng PORT phải là một số từ 1 đến 65535.")
    return range(int(port), int(port) + 1)


def is_instance(port: int, identity: str) -> bool:
    client = http.client.HTTPConnection(HOST, port, timeout=0.6)
    try:
        client.request("GET", "/api/instance")
        response = client.getresponse()
        if response.status != 200:
            return False
        data = json.loads(response.read(1024))
        return isinstance(data, dict) and data.get("app") == "novacut" and data.get("instance") == identity
    except (OSError, ValueError, http.client.HTTPException):
        return False
    finally:
        client.close()


def choose_port(ports: range, identity: str) -> tuple[int, socket.socket | None]:
    # Look for our running copy even if a lower port has become free since startup.
    reserved = None
    for port in ports:
        candidate = socket.socket()
        try:
            candidate.bind((HOST, port))
        except OSError:
            candidate.close()
            if is_instance(port, identity):
                if reserved:
                    reserved.close()
                return port, None
        else:
            if reserved is None:
                reserved = candidate
            else:
                candidate.close()
    if not reserved:
        raise RuntimeError("Cổng đang bận. Hãy đặt PORT khác hoặc bỏ PORT để máy tự chọn.")
    return reserved.getsockname()[1], reserved


def open_when_ready(port: int, identity: str) -> None:
    for _ in range(240):
        if is_instance(port, identity):
            try:
                if webbrowser.open(f"http://{HOST}:{port}"):
                    return
            except (OSError, webbrowser.Error):
                pass
            break
        time.sleep(0.25)
    print(f"Hãy mở http://{HOST}:{port} trong trình duyệt.", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="NovaCut AI Studio")
    parser.add_argument("--setup-only", action="store_true", help="Cài đặt và kiểm tra rồi thoát")
    parser.add_argument("--repair", action="store_true", help="Cài lại các thư viện Python")
    parser.add_argument("--no-browser", action="store_true", help="Không tự mở trình duyệt")
    args = parser.parse_args()
    os.chdir(ROOT)
    setup(args.repair)
    from dotenv import dotenv_values
    import uvicorn

    # Only use the supported settings, never replace the process PATH from .env.
    settings = dotenv_values(ROOT / ".env", interpolate=False)
    if settings.get("PORT"):
        os.environ.setdefault("PORT", settings["PORT"])
    os.environ.setdefault("U2NET_HOME", str(ROOT / "workspace/u2net_models"))
    from app.config import ensure_ffmpeg

    if args.setup_only or os.environ.get("NOVACUT_SETUP_ONLY") == "1":
        print("Đang kiểm tra FFmpeg, FFprobe, Node.js, npm và máy chủ…", flush=True)
        for exe in ensure_ffmpeg():
            subprocess.run([exe, "-version"], stdout=subprocess.DEVNULL, timeout=20, check=True)
        from app.main import app
        from app.ai_creator.github_setup import _npm_command, _tool
        node, npm = _tool("node"), _tool("npm")
        if not node or not npm:
            raise RuntimeError("Không tìm thấy Node.js hoặc npm trong môi trường NovaCut.")
        for command in ([node], _npm_command(npm, node)):
            subprocess.run([*command, "--version"], timeout=25, check=True)
        if not app.routes:
            raise RuntimeError("Không nạp được giao diện NovaCut.")
        print("Cài đặt thành công. Mở lại NovaCut bằng tệp khởi động.")
        return 0

    identity = hashlib.sha256(os.path.normcase(str(ROOT)).encode()).hexdigest()
    os.environ["NOVACUT_INSTANCE"] = identity
    port, reserved = choose_port(port_candidates(os.environ.get("PORT")), identity)
    print(f"NovaCut AI Studio • http://{HOST}:{port}", flush=True)
    browser = not args.no_browser and os.environ.get("NOVACUT_NO_BROWSER") != "1"
    if not reserved:
        if browser:
            open_when_ready(port, identity)
        return 0
    with reserved:
        print("Giữ cửa sổ này mở khi làm việc. Nhấn Ctrl+C để dừng.", flush=True)
        print("Đang chuẩn bị FFmpeg và FFprobe. Lần đầu có thể cần tải xuống…", flush=True)
        ensure_ffmpeg()
        if browser:
            threading.Thread(target=open_when_ready, args=(port, identity), daemon=True).start()
        # A single Windows worker uses ProactorEventLoop for FFmpeg subprocesses.
        config = uvicorn.Config("app.main:app", host=HOST, port=port, workers=1, loop="asyncio")
        server = uvicorn.Server(config)
        server.run(sockets=[reserved])
        return 0 if server.started else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, RuntimeError, ImportError, subprocess.SubprocessError) as exc:
        print(f"Không thể chạy NovaCut. {exc}", file=sys.stderr)
        print("Kiểm tra kết nối mạng, dung lượng và quyền ghi thư mục. Nếu thiếu thư viện, chạy lại với --repair.", file=sys.stderr)
        sys.exit(1)
