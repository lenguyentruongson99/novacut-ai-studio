"""Check speech recognition uploads locally without external services."""
from pathlib import Path
import unittest
from unittest.mock import patch

import httpx

from app import transcriber


class TranscriptionTests(unittest.TestCase):
    def test_groq_upload_contains_audio_and_both_timestamp_fields(self):
        def encode(args):
            Path(args[-1]).write_bytes(b"audio fixture")

        def receive(request):
            self.assertTrue(request.headers["content-type"].startswith("multipart/form-data"))
            body = request.read()
            self.assertIn(b'name="file"; filename="groq_c000.mp3"', body)
            self.assertIn(b"audio fixture", body)
            self.assertIn(b'name="language"\r\n\r\nvi', body)
            for unit in (b"word", b"segment"):
                self.assertIn(b'name="timestamp_granularities[]"\r\n\r\n' + unit, body)
            return httpx.Response(200, json={"segments": [{"start": 0, "end": 1, "text": "Xin chào!"}]})

        client = httpx.Client(transport=httpx.MockTransport(receive))
        with patch.object(transcriber, "ensure_ffmpeg", return_value=("ffmpeg", "ffprobe")), patch.object(
            transcriber, "run_cmd", side_effect=encode
        ), patch.object(httpx, "Client", return_value=client):
            chunks, lang = transcriber._transcribe_via_groq_cloud(
                Path("lời thoại.wav"), 1.0, "fixture", "vi", "vi"
            )
        self.assertEqual(lang, "vi")
        self.assertEqual(chunks[0]["text"], "Xin chào!")
