"""Offline UI contract checks. No browser, network, or provider accounts required."""
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from app.config import ensure_runtime_paths

ensure_runtime_paths()
ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "static"


class FrontendTests(unittest.TestCase):
    def test_static_controls_match_html(self):
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        muse = (STATIC / "muse.js").read_text(encoding="utf-8")
        plan = (STATIC / "plan.js").read_text(encoding="utf-8")
        github = (STATIC / "github.js").read_text(encoding="utf-8")
        ids = re.findall(r'\sid="([^"]+)"', html)
        self.assertEqual(len(ids), len(set(ids)))
        tabs = re.findall(r'data-ws="([^"]+)"', html)
        self.assertEqual(len(set(tabs)), 9)
        refs = {"ws-" + tab for tab in tabs}
        refs.update(re.findall(r'data-(?:ctab|dhtab)="([^"]+)"', html))
        refs.update(re.findall(r'getElementById\("([^"]+)"\)', js + muse + plan + github))
        refs.update("muse" + suffix for suffix in re.findall(r'\$\("([^"]+)"\)', muse))
        refs.update("plan" + suffix for suffix in re.findall(r'\$\("([^"]+)"\)', plan))
        refs.update("gh" + suffix for suffix in re.findall(r'\$\("([^"]+)"\)', github))
        refs.update("plan" + suffix for suffix in re.findall(r'plan\("([^"]+)"\)', github))
        dynamic_ids = re.findall(r'\sid="([\w-]+)"', js)
        self.assertEqual(refs.difference(ids, dynamic_ids), set())

    def test_main_api_paths(self):
        js = (STATIC / "app.js").read_text(encoding="utf-8")
        main = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
        routes = {
            re.sub(r"{[^}]+}", "{}", path)
            for path in re.findall(r'@app\.\w+\("([^"]+)"', main)
        }
        # Template literals interpolate IDs in place of FastAPI path parameters.
        calls = re.findall(r'(?:fetch|checkedRequest|removeHistoryItem|clearHistory)\(["`](/api/[^"`]+)["`]', js)
        calls.extend(re.findall(r'watchJobResult\("[^"]+", `(/api/[^`]+)`', js))
        self.assertTrue(calls)
        for path in set(calls):
            url = path.split("?")[0].removesuffix("${q}")
            self.assertIn(re.sub(r"\${[^}]+}", "{}", url), routes)

    @unittest.skipUnless(shutil.which("node"), "Install Node.js to run the UI smoke test")
    def test_ui_events(self):
        subprocess.run(["node", str(ROOT / "tests" / "frontend.js")], check=True, timeout=20)

    @unittest.skipUnless(shutil.which("node"), "Install Node.js to run the plan UI test")
    def test_storyboard_events(self):
        subprocess.run(["node", str(ROOT / "tests" / "plan_frontend.js")], check=True, timeout=20)

    @unittest.skipUnless(shutil.which("node"), "Install Node.js to run the web film UI test")
    def test_web_film_events(self):
        subprocess.run(["node", str(ROOT / "tests" / "web_film_frontend.js")], check=True, timeout=20)

    @unittest.skipUnless(shutil.which("node"), "Install Node.js to run the GitHub tools UI test")
    def test_github_tools(self):
        subprocess.run(["node", str(ROOT / "tests" / "github_frontend.js")], check=True, timeout=20)
