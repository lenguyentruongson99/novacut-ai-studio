"""Optional on-device Vietnamese voices. No downloads during app startup."""
from __future__ import annotations

import asyncio
import os
import shutil
import sys
import tempfile
from importlib.util import find_spec
from pathlib import Path
from threading import Lock

from dotenv import dotenv_values

from ..config import BASE_DIR, venv_executable
from .muse_pool import QueueError

_voice_lock = Lock()
_engine = None
_PIPER_MODEL = "vi_VN-vais1000-medium.onnx"
_PENDING = ".novacut-pending"
_PIPER_ERROR = "Chưa chạy được Piper. Kiểm tra chương trình, giọng tiếng Việt .onnx và tệp .onnx.json đi kèm."
_VIENEU_ERROR = "Chưa nạp được VieNeu-TTS. Kiểm tra gói vieneu và mô hình v3 Nano trên máy."
_TURBO_ERROR = "Không đọc được giọng Hải Đăng. Kiểm tra mô hình VieNeu v3 Turbo và bộ giải mã MOSS trên máy."
_TURBO_MARKER = ".novacut-v3turbo"
PODCAST_PRESETS = {"female": ("Đoan Trang", "Trúc Ly"), "male": ("Xuân Vĩnh", "Hải Đăng")}


def _executable(path: Path) -> bool:
    return path.is_file() and os.access(path, os.X_OK)


def _isolated_python(tool: str, module: str) -> Path | None:
    folder = BASE_DIR / ".runtime/github" / tool
    if (folder / _PENDING).exists():
        return None
    python = venv_executable(folder)
    package = f"site-packages/{module}/__init__.py"
    pattern = f"Lib/{package}" if sys.platform == "win32" else f"lib/python*/{package}"
    if _executable(python) and any(folder.glob(pattern)):
        return python
    return None


def vieneu_turbo() -> bool:
    """Only a verified managed installation opts into the cached Turbo engine."""
    python = _isolated_python("vieneu", "vieneu")
    return bool(python and (python.parent.parent / _TURBO_MARKER).is_file())


def podcast_python() -> Path | None:
    """Use the dedicated two-speaker environment or a verified legacy Turbo install."""
    python = _isolated_python("vieneu-turbo", "vieneu")
    if python and (python.parent.parent / _TURBO_MARKER).is_file():
        return python
    if vieneu_turbo():
        return _isolated_python("vieneu", "vieneu")
    return None


def _piper_settings() -> tuple[list[str], Path] | None:
    try:
        return _locate_piper()
    except (ValueError, OSError, RuntimeError):
        # A malformed local path or partially installed model must not stop startup.
        return None


def _locate_piper() -> tuple[list[str], Path] | None:
    # Only local configuration may set executable and model paths. Neither
    # the API request nor the generated narration can supply a command.
    install = BASE_DIR / ".runtime/github/piper"
    values = dotenv_values(BASE_DIR / ".env", interpolate=False)

    def option(name: str) -> str:
        return (os.environ.get(name, values.get(name)) or "").strip()

    selected_model = option("NOVACUT_PIPER_MODEL")
    model = BASE_DIR / Path(selected_model).expanduser() if selected_model else install / "voices" / _PIPER_MODEL
    config = model.with_suffix(".onnx.json")
    if model.suffix != ".onnx" or not model.is_file() or not config.is_file():
        return None
    if not model.stat().st_size or not config.stat().st_size:
        return None
    selected_binary = option("NOVACUT_PIPER_BIN")
    if selected_binary:
        exe = BASE_DIR / Path(selected_binary).expanduser()
        return ([str(exe)], model) if _executable(exe) else None
    for exe in (venv_executable(install, "piper"), venv_executable(install, "piper-tts"),
                venv_executable(BASE_DIR / ".venv", "piper")):
        if _executable(exe):
            return [str(exe)], model
    for module in ("piper_tts", "piper"):
        python = _isolated_python("piper", module)
        if python:
            utf8 = ["-X", "utf8"] if sys.platform == "win32" else []
            return [str(python), "-I", *utf8, "-m", module], model
    system_binary = shutil.which("piper")
    return ([system_binary], model) if system_binary else None


def available_voices() -> list[str]:
    voices = []
    if sys.platform == "darwin" and Path("/usr/bin/say").is_file():
        voices.append("system")
    if find_spec("vieneu") is not None or _isolated_python("vieneu", "vieneu"):
        voices.append("vieneu")
    if _piper_settings():
        voices.append("piper")
    return voices


async def _voice_command(command: list[str], text: str, destination: Path, error: str, timeout: int) -> None:
    # Send text through stdin only. Output is published after a successful
    # exit, and shutdown reaps any active renderer before deleting its files.
    try:
        with tempfile.TemporaryDirectory(dir=destination.parent, prefix=".voice-") as tmp:
            output = Path(tmp) / "voice.wav"
            proc = await asyncio.create_subprocess_exec(
                *command, cwd=tmp, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
                env={**os.environ, "PYTHONIOENCODING": "utf-8"} if sys.platform == "win32" else None,
            )
            try:
                await asyncio.wait_for(proc.communicate((text + "\n").encode("utf-8")), timeout)
            finally:
                if proc.returncode is None:
                    try:
                        proc.kill()
                    except ProcessLookupError:
                        pass
                    await proc.wait()
            if proc.returncode or output.is_symlink() or not 44 < output.stat().st_size <= 40 * 1024**2:
                raise QueueError(error)
            output.replace(destination)
    except (OSError, ValueError, TimeoutError):
        raise QueueError(error) from None


async def synthesize_piper(text: str, destination: Path):
    settings = _piper_settings()
    if not settings:
        raise QueueError(_PIPER_ERROR)
    program, model = settings
    await _voice_command([*program, "-m", str(model), "-f", "voice.wav"], text, destination, _PIPER_ERROR, 90)


async def prepare_piper():
    # Detect corrupt or incompatible ONNX models before dispatching paid clips.
    from .film_dub import _read_voice

    with tempfile.TemporaryDirectory(prefix="novacut-piper-") as tmp:
        path = Path(tmp) / "check.wav"
        await synthesize_piper("Xin chào.", path)
        try:
            await asyncio.to_thread(_read_voice, path)
        except (ValueError, RuntimeError, OSError):
            raise QueueError(_PIPER_ERROR) from None


def _render(text: str | None = None) -> bytes:
    """Use the CPU model with its bundled voice, never the hosted inference API."""
    global _engine
    # The same model serves the entire batch. Serialise even after cancellation,
    # because a worker thread may still be finishing the last clip.
    with _voice_lock:
        if _engine is None:
            from vieneu import Vieneu
            _engine = Vieneu(mode="v3nano")
        if not text:
            return b""
        with tempfile.TemporaryDirectory(prefix="novacut-vieneu-") as tmp:
            audio = _engine.infer(text, voice="Minh Quân")
            output = Path(tmp) / "speech.wav"
            _engine.save(audio, str(output))
            if not 44 < output.stat().st_size <= 40 * 1024**2:
                raise ValueError("Tệp giọng đọc không hợp lệ.")
            return output.read_bytes()


_VIENEU_SCRIPT = """
import sys
from vieneu import Vieneu
voice = Vieneu(mode="v3nano")
text = sys.stdin.buffer.read().decode("utf-8").strip()
voice.save(voice.infer(text, voice="Minh Quân"), "voice.wav")
"""

_TURBO_SCRIPT = """
import os, sys
os.environ.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1", TRANSFORMERS_OFFLINE="1")
from vieneu import Vieneu
voice = Vieneu(mode="v3turbo", device="cpu", threads=2)
text = sys.stdin.buffer.read().decode("utf-8").strip()
voice.save(voice.infer(text), "voice.wav")
"""


async def _external_vieneu(python: Path, text: str, path: Path):
    if (python.parent.parent / _TURBO_MARKER).is_file():
        await _voice_command([str(python), "-I", "-B", "-c", _TURBO_SCRIPT], text, path, _TURBO_ERROR, 600)
        return
    await _voice_command([str(python), "-I", "-c", _VIENEU_SCRIPT], text, path, _VIENEU_ERROR, 600)


async def prepare_vieneu():
    if python := _isolated_python("vieneu", "vieneu"):
        with tempfile.TemporaryDirectory(prefix="novacut-vieneu-") as tmp:
            path = Path(tmp) / "check.wav"
            await _external_vieneu(python, "Xin chào.", path)
            if vieneu_turbo():
                from .film_dub import _read_voice

                try:
                    await asyncio.to_thread(_read_voice, path)
                except (ValueError, RuntimeError, OSError):
                    raise QueueError(_TURBO_ERROR) from None
        return
    try:
        await asyncio.to_thread(_render)
    except (ImportError, RuntimeError, OSError, ValueError, TypeError, AttributeError, KeyError):
        raise QueueError(_VIENEU_ERROR) from None


async def synthesize_vieneu(text: str, destination: Path):
    if python := _isolated_python("vieneu", "vieneu"):
        await _external_vieneu(python, text, destination)
        return
    try:
        wav = await asyncio.to_thread(_render, text)
        destination.write_bytes(wav)
    except (ImportError, RuntimeError, OSError, ValueError, TypeError, AttributeError, KeyError):
        raise QueueError("VieNeu không tạo được lời đọc. Kiểm tra mô hình hoặc chọn giọng khác.") from None
