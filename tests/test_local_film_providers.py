"""Local writing and narration adapters, without installing or downloading models."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx

from app import ai_hub
from app.ai_creator import local_voice
from app.ai_creator.muse_pool import QueueError


class LocalFilmProviders(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        # A real isolated VieNeu installation must not run in the SDK mock tests.
        self.enterContext(patch.object(local_voice, "_isolated_python", return_value=None))

    def test_ollama_never_uses_a_cloud_key_or_proxy(self):
        with patch.dict(os.environ, NOVACUT_OLLAMA_MODEL="example:4b"):
            creds = ai_hub.resolve_active_llm_credentials("ollama", inline_api_key="unrelated")
        self.assertEqual(creds["api_key"], "")
        self.assertEqual(creds["model"], "example:4b")
        with patch.object(ai_hub.httpx, "Client") as client:
            post = client.return_value.__enter__.return_value.post
            post.return_value = httpx.Response(200, json={"message": {"content": '{"shots":[]}'}})
            answer = ai_hub.call_llm_text("Đạo diễn", "Khu chợ đêm", creds, json_mode=True)
            self.assertFalse(client.call_args.kwargs["trust_env"])
            self.assertEqual(post.call_args.args[0], "http://127.0.0.1:11434/api/chat")
            body = post.call_args.kwargs["json"]
            self.assertEqual(body["format"], "json")
            self.assertFalse(body["stream"])
            self.assertNotIn("unrelated", str(post.call_args))
            self.assertEqual(json.loads(answer), {"shots": []})
            post.return_value = httpx.Response(404, text="private-upstream-text")
            with self.assertRaises(RuntimeError) as err:
                ai_hub.call_llm_text("Đạo diễn", "Khu chợ đêm", creds)
            self.assertNotIn("private-upstream-text", str(err.exception))

    def test_ollama_unconfigured_or_cloud_model_does_not_fall_back(self):
        with patch.object(ai_hub, "load_ai_connections",
                          return_value=ai_hub.AIConnectionsConfig(openai_api_key="other")):
            for model in ("", "test:cloud", "test-cloud"):
                with patch.dict(os.environ, NOVACUT_OLLAMA_MODEL=model):
                    self.assertIsNone(ai_hub.resolve_active_llm_credentials("ollama"))

    async def test_vieneu_preset_reuses_local_model_across_scenes(self):
        engine = Mock()
        engine.infer.return_value = b"short-test-data" * 20
        engine.save.side_effect = lambda audio, path: Path(path).write_bytes(audio)
        provider = SimpleNamespace(Vieneu=Mock(return_value=engine))
        with (patch.dict(sys.modules, {"vieneu": provider}), patch.object(local_voice, "_engine", None),
              tempfile.TemporaryDirectory() as tmp):
            await local_voice.prepare_vieneu()
            for n in range(2):
                target = Path(tmp) / f"{n}.wav"
                await local_voice.synthesize_vieneu(f"Cảnh {n}", target)
                self.assertEqual(target.read_bytes(), engine.infer.return_value)
            provider.Vieneu.assert_called_once_with(mode="v3nano")
            self.assertEqual(engine.infer.call_count, 2)
            engine.infer.assert_called_with("Cảnh 1", voice="Minh Quân")

    async def test_vieneu_missing_fails_before_output_without_online_fallback(self):
        with (patch.dict(sys.modules, {"vieneu": None}), patch.object(local_voice, "_engine", None),
              self.assertRaises(QueueError)):
            await local_voice.prepare_vieneu()
