import asyncio
import json
import os
import signal
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from app.ai_creator import github_setup as setup
from app.ai_creator import local_voice
from app.ai_creator.muse_pool import QueueError
from app.config import venv_executable


def tool_filename(name):
    if os.name == "nt":
        return name + (".cmd" if name == "npm" else ".exe")
    return name


def executable(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    path.chmod(0o700)


class SetupTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / ".runtime/github"
        self.bin = self.base / ".runtime/bin"
        for tool in ("uv", "node", "npm", "ollama"):
            executable(self.bin / tool_filename(tool))
        self.enterContext(patch.object(setup, "BASE_DIR", self.base))
        self.enterContext(patch.object(local_voice, "BASE_DIR", self.base))
        self.enterContext(patch.object(local_voice, "find_spec", return_value=None))
        self.killpg = self.enterContext(patch.object(os, "killpg", create=True))
        self.enterContext(patch.object(setup, "_services", {}))
        self.enterContext(patch.object(setup, "_busy", set()))
        self.enterContext(patch.dict(os.environ, {"NOVACUT_COMFYUI_DIR": "", "NOVACUT_MPT_DIR": "",
                                                   "NOVACUT_PIPER_MODEL": "", "NOVACUT_PIPER_BIN": ""}))
        self.progress = Mock()

    def assert_stopped(self, proc):
        if os.name == "posix":
            self.assertEqual([call.args for call in self.killpg.call_args_list],
                             [(proc.pid, signal.SIGTERM), (proc.pid, signal.SIGKILL)])
        else:
            proc.terminate.assert_called_once()

    async def test_only_fixed_project_ids_are_actionable(self):
        with patch.object(setup, "_spawn") as spawn, patch.object(setup, "_listening") as listening:
            for project in ("", "../piper", "upscayl", "piper --version", "/tmp/example", "sources"):
                self.assertFalse(setup.can_start(project))
                self.assertFalse(setup.can_install(project))
                self.assertFalse(setup.installed(project))
                with self.assertRaises(QueueError):
                    await setup.start(project, self.progress)
                with self.assertRaises(QueueError):
                    await setup.install(project, self.progress)
            spawn.assert_not_called()
            listening.assert_not_called()
        self.assertFalse(self.root.exists())

    async def fake_run(self, argv, cwd, step):
        if "venv" in argv:
            folder = Path(argv[-1])
            executable(venv_executable(folder))
            (folder / "pyvenv.cfg").touch()
        if "pip" in argv:
            self.assertEqual(argv[argv.index("--python") + 1], str(venv_executable(cwd)))
            if cwd.name in ("vieneu", "vieneu-turbo"):
                lib = "Lib" if os.name == "nt" else "lib/python3.12"
                path = cwd / lib / "site-packages/vieneu"
                path.mkdir(parents=True, exist_ok=True)
                (path / "__init__.py").touch()
            else:
                executable(venv_executable(cwd, "open-webui" if cwd.name == "webui" else cwd.name))
        if "piper_tts.download_voices" in argv:
            stage = Path(argv[argv.index("--data-dir") + 1])
            model = stage / "vi_VN-vais1000-medium.onnx"
            model.write_bytes(b"onnx")
            model.with_suffix(".onnx.json").write_bytes(b"{}")
        if "piper_tts" in argv:
            (cwd / "test.wav").write_bytes(bytes(120))
        if "--ignore-scripts" in argv:
            if os.name == "nt":
                cli = cwd / "node_modules/@remotion/cli"
                cli.mkdir(parents=True)
                (cli / "package.json").write_text('{"bin":{"remotion":"remotion-cli.js"}}', encoding="utf-8")
                (cli / "remotion-cli.js").touch()
            else:
                executable(cwd / "node_modules/.bin/remotion")

    async def test_installs_stay_in_separate_environments_and_use_fixed_models(self):
        with patch.object(setup, "_run", side_effect=self.fake_run) as run:
            for project in ("piper", "vieneu", "iopaint", "webui", "remotion"):
                self.assertTrue(setup.can_install(project))
                await setup.install(project, self.progress)
                self.assertTrue(setup.installed(project))
                self.assertEqual(self.progress.call_args.args[0], 100)
            commands = [call.args[0] for call in run.await_args_list]
            self.assertTrue(all(call.args[1].is_relative_to(self.root) for call in run.await_args_list))
            self.assertTrue(any("v3nano" in argv[-1] for argv in commands))
            self.assertEqual(sum("venv" in argv for argv in commands), 4)
            self.assertTrue((self.root / "piper/voices/vi_VN-vais1000-medium.onnx.json").is_file())
            self.assertTrue(json.loads((self.root / "remotion/package.json").read_text())["private"])
            npm = next(argv for argv in commands if "--ignore-scripts" in argv)
            self.assertEqual(npm[:2], [str(self.bin / tool_filename("npm")), "install"])
            if os.name == "nt":
                self.assertNotIn(str(self.root / "remotion"), npm)
            else:
                self.assertEqual(npm[npm.index("--prefix") + 1], str(self.root / "remotion"))
            self.assertIn("remotion@4.0.551", npm)
            self.assertIn("@remotion/cli@4.0.551", npm)
            self.assertFalse((self.base / ".venv").exists())
            self.assertFalse(setup.can_start("piper"))
            self.assertTrue(setup.can_start("iopaint"))
            self.assertTrue(setup.can_start("webui"))

    async def test_failed_piper_download_preserves_installed_voice_and_can_retry(self):
        async def partial(argv, cwd, step):
            if "piper_tts.download_voices" in argv:
                return
            await self.fake_run(argv, cwd, step)

        with patch.object(setup, "_run", side_effect=self.fake_run):
            await setup.install("piper", self.progress)
        with patch.object(setup, "_run", side_effect=partial) as run:
            with self.assertRaises(QueueError):
                await setup.install("piper", self.progress)
            self.assertFalse(any("venv" in call.args[0] for call in run.await_args_list))
        self.assertTrue(setup.installed("piper"))
        self.assertFalse(setup._busy)

    async def test_vieneu_model_failure_stays_unavailable_until_successful_retry(self):
        async def missing_model(argv, cwd, step):
            if "-c" in argv:
                self.assertFalse(setup.installed("vieneu"))
                raise QueueError("Tải mô hình thất bại.")
            await self.fake_run(argv, cwd, step)

        with patch.object(setup, "_run", side_effect=missing_model), self.assertRaises(QueueError):
            await setup.install("vieneu", self.progress)
        self.assertFalse(setup.installed("vieneu"))
        self.assertNotIn("vieneu", local_voice.available_voices())
        with patch.object(setup, "_run", side_effect=self.fake_run):
            await setup.install("vieneu", self.progress)
        self.assertTrue(setup.installed("vieneu"))
        self.assertIn("vieneu", local_voice.available_voices())

    async def test_turbo_isolated_from_nano_and_requires_offline_probe(self):
        async def fail_offline(argv, cwd, step):
            if argv[-1] == "check":
                self.assertIsNone(local_voice.podcast_python())
                self.assertIn("HF_HUB_OFFLINE", argv[-2])
                compile(argv[-2], "probe", "exec")
                raise QueueError("MOSS unavailable")
            await self.fake_run(argv, cwd, step)

        with patch.object(setup, "_run", side_effect=fail_offline):
            await setup.install("vieneu", self.progress)
            with self.assertRaisesRegex(QueueError, "MOSS"):
                await setup.install("vieneu-turbo", self.progress)
        self.assertFalse(setup.installed("vieneu-turbo"))
        self.assertTrue(setup.installed("vieneu"))
        with patch.object(setup, "_run", side_effect=self.fake_run) as run:
            await setup.install("vieneu-turbo", self.progress)
            self.assertEqual([c.args[0][-1] for c in run.await_args_list if "-c" in c.args[0]],
                             ["download", "check"])
        self.assertFalse(local_voice.vieneu_turbo())
        self.assertEqual(local_voice.podcast_python(), venv_executable(self.root / "vieneu-turbo"))
        self.assertEqual(local_voice._isolated_python("vieneu", "vieneu"), venv_executable(self.root / "vieneu"))

    async def test_verified_existing_turbo_still_works(self):
        with patch.object(setup, "_run", side_effect=self.fake_run):
            await setup.install("vieneu", self.progress)
        self.assertIsNone(local_voice.podcast_python())
        (self.root / "vieneu" / local_voice._TURBO_MARKER).touch()
        self.assertEqual(local_voice.podcast_python(), venv_executable(self.root / "vieneu"))
        self.assertTrue(setup.installed("vieneu-turbo"))

    async def test_cannot_reinstall_into_unrelated_folder(self):
        path = self.root / "vieneu"
        path.mkdir(parents=True)
        (path / "mydata.txt").touch()
        with patch.object(setup, "_run") as run:
            with self.assertRaises(QueueError):
                await setup.install("vieneu", self.progress)
            run.assert_not_called()

    async def test_checkout_requires_explicit_configuration_and_existing_venv(self):
        path = self.root / "sources/comfyui"
        executable(venv_executable(path / ".venv"))
        (path / "main.py").touch()
        self.assertFalse(setup.can_start("comfyui"))
        (self.base / ".env").write_text("NOVACUT_COMFYUI_DIR=relative/path\n")
        self.assertFalse(setup.can_start("comfyui"))
        (self.base / ".env").write_text(f"NOVACUT_COMFYUI_DIR={path}\n", encoding="utf-8")
        self.assertTrue(setup.can_start("comfyui"))
        argv, cwd, _ = setup._command("comfyui")
        self.assertEqual(cwd, path)
        self.assertIn("--disable-all-custom-nodes", argv)
        self.assertEqual(argv[2:6], ["--listen", "127.0.0.1", "--port", "8188"])

    async def test_moneyprinter_requires_safe_config_before_start(self):
        path = self.base / "MPT"
        executable(venv_executable(path / ".venv"))
        (path / "app").mkdir()
        (path / "app/asgi.py").touch()
        with patch.dict(os.environ, {"NOVACUT_MPT_DIR": str(path)}), \
             patch.object(setup, "_listening", return_value=False), patch.object(setup, "_spawn") as spawn:
            for enabled in ("", "[app]\nupload_post_auto_upload=true\n"):
                (path / "config.toml").write_text(enabled)
                with self.assertRaises(QueueError):
                    await setup.start("moneyprinter", self.progress)
            spawn.assert_not_called()
            (path / "config.toml").write_text("[app]\nupload_post_auto_upload=false\n")
            argv, cwd, _ = setup._command("moneyprinter")
            self.assertEqual(cwd, path)
            self.assertIn("app.asgi:app", argv)
            self.assertEqual(argv[-4:], ["--host", "127.0.0.1", "--port", "8080"])

    async def test_remotion_install_does_not_modify_other_projects(self):
        path = self.root / "remotion"
        path.mkdir(parents=True)
        (path / "package.json").write_text('{"name": "my-project"}')
        with patch.object(setup, "_run") as run:
            with self.assertRaises(QueueError):
                await setup.install("remotion", self.progress)
            run.assert_not_called()

    async def test_cli_arguments_and_child_environment(self):
        for project, port in (("iopaint", 8089), ("webui", 8081)):
            argv, cwd, env = setup._command(project)
            self.assertEqual(argv[-4:], ["--host", "127.0.0.1", "--port", str(port)])
            self.assertEqual(cwd, self.root / project)
        argv, cwd, env = setup._command("ollama")
        self.assertEqual(argv, [str(self.bin / tool_filename("ollama")), "serve"])
        self.assertEqual(env["OLLAMA_HOST"], "127.0.0.1:11434")
        with patch.dict(os.environ, {"MUSE_GATEWAY_API_KEY": "secret", "PYTHONPATH": "secret"}), \
             patch.object(asyncio, "create_subprocess_exec") as create:
            await setup._spawn(argv, cwd, **env)
            self.assertNotIn("secret", create.call_args.kwargs["env"].values())
            self.assertEqual(create.call_args.kwargs["start_new_session"], os.name == "posix")

    async def test_service_only_runs_once_and_is_reaped(self):
        proc = Mock(returncode=None, wait=AsyncMock(return_value=0))
        with patch.object(setup, "_listening", side_effect=[False, True]), \
             patch.object(setup, "_spawn", return_value=proc) as spawn:
            self.assertTrue(setup.can_start("ollama"))
            await setup.start("ollama", self.progress)
            self.assertFalse(setup.can_start("ollama"))
            with self.assertRaises(QueueError):
                await setup.start("ollama", self.progress)
            spawn.assert_awaited_once()
            await setup.close_services()
            await setup.close_services()
            self.assert_stopped(proc)
            proc.wait.assert_awaited_once()
            self.assertTrue(setup.can_start("ollama"))

    async def test_cancellation_stops_child_and_allows_retry(self):
        proc = Mock(returncode=None, wait=AsyncMock(return_value=0))
        with patch.object(setup, "_listening", side_effect=[False, asyncio.CancelledError]), \
             patch.object(setup, "_spawn", return_value=proc):
            with self.assertRaises(asyncio.CancelledError):
                await setup.start("ollama", self.progress)
            self.assert_stopped(proc)
            self.assertFalse(setup._services)
            self.assertFalse(setup._busy)

    async def test_occupied_port_and_early_exit_do_not_claim_success(self):
        with patch.object(setup, "_listening", return_value=True), patch.object(setup, "_spawn") as spawn:
            with self.assertRaises(QueueError):
                await setup.start("ollama", self.progress)
            spawn.assert_not_called()
        with patch.object(setup, "_listening", return_value=False), \
             patch.object(setup, "_spawn", return_value=Mock(returncode=1)):
            with self.assertRaises(QueueError):
                await setup.start("ollama", self.progress)
            self.assertFalse(setup._services)

    async def test_install_timeout_terminates_and_does_not_leak_subprocess_output(self):
        proc = Mock(returncode=None, wait=AsyncMock(side_effect=[TimeoutError("secret"), 0]))
        with patch.object(setup, "_spawn", return_value=proc):
            with self.assertRaises(QueueError) as exc:
                await setup.install("piper", self.progress)
            self.assertNotIn("secret", str(exc.exception))
            self.assert_stopped(proc)
            self.assertFalse(setup._busy)

    async def test_force_kill_after_grace_period_reaps_child(self):
        proc = Mock(returncode=None, wait=AsyncMock(side_effect=[TimeoutError(), -9]))
        await setup._stop(proc)
        self.assert_stopped(proc)
        self.assertEqual(proc.wait.await_count, 2)
