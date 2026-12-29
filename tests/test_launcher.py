"""Offline tests of launcher discovery and install failures."""
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import launch


class LauncherTests(unittest.TestCase):
    def test_port_validation(self):
        self.assertEqual(list(launch.port_candidates(None)), list(range(8765, 8775)))
        self.assertEqual(list(launch.port_candidates("9200")), [9200])
        for port in ("123456", "0", "-1", " 42", "1e3", "65536", "a"):
            with self.assertRaises(ValueError):
                launch.port_candidates(port)

    def test_other_copies_are_not_reused(self):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({"app": "novacut", "instance": "this copy"}).encode())

            def log_message(self, *args):
                pass

        with HTTPServer((launch.HOST, 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                port = server.server_port
                with self.assertRaises(RuntimeError):
                    launch.choose_port(range(port, port + 1), "another copy")
                self.assertEqual(launch.choose_port(range(port, port + 1), "this copy"), (port, None))
            finally:
                server.shutdown()
                thread.join(timeout=2)

    def test_launcher_reserves_only_a_loopback_port(self):
        port, listener = launch.choose_port(range(0, 1), "test")
        with listener:
            self.assertEqual(listener.getsockname(), (launch.HOST, port))
            with socket.socket() as other, self.assertRaises(OSError):
                other.bind((launch.HOST, port))

    def test_failed_install_is_retried_and_repair_forces_reinstall(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.multiple(launch, ROOT=root, VENV=root))
        self.enterContext(patch.object(sys, "prefix", str(root)))
        self.enterContext(patch.dict(launch.os.environ, NOVACUT_UV="uv"))
        req = root / "requirements.txt"
        req.write_text("aiofiles\n")
        stamp = root / ".req_sha256"
        with patch.object(subprocess, "run", side_effect=subprocess.CalledProcessError(1, "uv")):
            with self.assertRaises(subprocess.CalledProcessError):
                launch.setup(False)
        self.assertFalse(stamp.exists())
        with patch.object(subprocess, "run") as run:
            launch.setup(False)
            launch.setup(False)
            run.assert_called_once()
            self.assertEqual(stamp.read_text().strip(), hashlib.sha256(req.read_bytes()).hexdigest())
            launch.setup(True)
            self.assertIn("--reinstall", run.call_args.args[0])

    def test_both_desktop_launchers_use_the_same_entrypoint(self):
        for name in ("run.sh", "Mo_NovaCut_AI_Studio.bat"):
            text = (launch.ROOT / name).read_text(encoding="utf-8")
            self.assertIn("launch.py", text)
            self.assertIn("--python 3.12", text)
            self.assertNotIn("rm -rf .venv", text)
            self.assertNotIn("ExecutionPolicy", text)
        self.assertIn("Get-FileHash", text)
