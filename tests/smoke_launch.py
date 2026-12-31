"""Run on a clean checkout only. Exercise the real HTTP server without opening a browser."""
import http.client
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
HOST = "127.0.0.1"


def get(port, path):
    conn = http.client.HTTPConnection(HOST, port, timeout=5)
    try:
        conn.request("GET", path)
        response = conn.getresponse()
        assert response.status == 200, (path, response.status)
        return response.read()
    finally:
        conn.close()


def check():
    with socket.socket() as s:
        s.bind((HOST, 0))
        port = s.getsockname()[1]
    env = dict(os.environ, PORT=str(port), NOVACUT_NO_BROWSER="1", NOVACUT_SETUP_ONLY="0")
    command = [sys.executable, "launch.py", "--no-browser"]
    proc = subprocess.Popen(command, cwd=ROOT, env=env)
    try:
        for _ in range(120):
            if proc.poll() is not None:
                raise RuntimeError(f"Startup stopped with code {proc.returncode}")
            try:
                ident = json.loads(get(port, "/api/instance"))
                break
            except OSError:
                time.sleep(0.5)
        else:
            raise RuntimeError("Startup timed out")
        assert ident["app"] == "novacut" and ident["instance"]
        assert b"NovaCut" in get(port, "/")
        for route in ("/app.js", "/compact.css", "/api/config", "/api/creator/jobs", "/api/creator/muse/config"):
            assert get(port, route)
        for asset in ("/whatif.js", "/whatif.css", "/whatif-poster.jpg", "/whatif-demo.mp4"):
            assert len(get(port, asset)) > 1000, asset
        info = json.loads(get(port, "/api/whatif/info"))
        languages = {"vi", "de", "en", "th", "es", "fr"}
        assert set(info["languages"]) == languages
        assert all(len(info["voice_names"][lang]) == 2 for lang in languages)
        assert len(info["titles"]) == 6
        assert all(set(titles) == languages for titles in info["titles"].values())
        print("What If 3D assets, six language options and voices OK", flush=True)
        subprocess.run(command, cwd=ROOT, env=env, check=True, timeout=20)
        assert proc.poll() is None and json.loads(get(port, "/api/instance")) == ident
        print("NovaCut HTTP, assets and second launch OK", flush=True)
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


if __name__ == "__main__":
    check()
