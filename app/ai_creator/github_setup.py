"""Install optional tools on request and manage only loopback services we launch."""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import signal
import sys
import tempfile
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path

from dotenv import dotenv_values

from ..config import BASE_DIR, venv_executable
from . import github_checkout
from .local_voice import (_PENDING, _TURBO_MARKER, PODCAST_PRESETS, _isolated_python,
                          available_voices, podcast_python)
from .muse_pool import QueueError

Progress = Callable[[int, str], None]
_PYTHON = {
    "piper": ("3.12", "piper-tts==1.9.2"),
    "vieneu": ("3.12", "vieneu==3.9.2"),
    "vieneu-turbo": ("3.13", "vieneu==3.8.4"),
    "iopaint": ("3.11", "IOPaint==1.6.0"),
    "webui": ("3.12", "open-webui==0.14.3"),
}
_REMOTION = ("remotion@4.0.551", "@remotion/cli@4.0.551", "react@19.2.4", "react-dom@19.2.4")
_VOICE = "vi_VN-vais1000-medium"
_HOST = "127.0.0.1"
_PORTS = {"webui": 8081, "iopaint": 8089, "comfyui": 8188, "moneyprinter": 8080, "ollama": 11434}
_SOURCES = {"comfyui": "NOVACUT_COMFYUI_DIR", "moneyprinter": "NOVACUT_MPT_DIR"}
_services: dict[str, asyncio.subprocess.Process] = {}
_busy: set[str] = set()

# Use only the CPU inference dependencies. The upstream web UI and training
# stack are unnecessary for Podcast and can be incompatible with the main app.
_TURBO_DEPS = (
    "sea-g2p==0.10.0", "onnxruntime>=1.20,<2", "numpy>=2,<3", "soundfile>=0.12",
    "soxr>=0.5", "kaldi-native-fbank>=1.20", "tokenizers>=0.20", "huggingface_hub>=1,<3", "PyYAML",
)
_TURBO_CHECK = """
import os, sys
os.environ.update(HF_HUB_DISABLE_TELEMETRY="1", HF_HUB_DISABLE_IMPLICIT_TOKEN="1")
offline = sys.argv[1] == "check"
if offline:
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    from functools import partial
    import huggingface_hub as hub
    hub.hf_hub_download = partial(hub.hf_hub_download, local_files_only=True)
    hub.snapshot_download = partial(hub.snapshot_download, local_files_only=True)
from vieneu import Vieneu
engine = Vieneu(mode="v3turbo", device="cpu", threads=3)
voices = {name for _, name in engine.list_preset_voices()}
for choices in %s:
    name = next(voice for voice in choices if voice in voices)
    if offline:
        import numpy as np
        samples = engine.infer("Xin chào.", voice=name, temperature=.74)
        if len(samples) < 1000 or not np.isfinite(samples).all() or np.max(np.abs(samples)) < .001:
            raise ValueError("Missing audio")
""" % ascii(list(PODCAST_PRESETS.values()))


def _root() -> Path:
    return BASE_DIR / ".runtime/github"


def _executable(path: Path) -> bool:
    return path.is_file() and os.access(path, os.X_OK)


def _path() -> str:
    if sys.platform == "win32":
        return os.environ.get("PATH", os.defpath)
    # Finder launches may lack the PATH entries used by the user's terminal.
    return os.pathsep.join([os.environ.get("PATH", os.defpath), str(Path.home() / ".local/bin"),
                            "/opt/homebrew/bin", "/usr/local/bin"])


def _tool(name: str) -> str | None:
    suffix = ""
    if sys.platform == "win32":
        suffix = ".cmd" if name == "npm" else ".exe"
    candidates = [BASE_DIR / ".runtime/bin" / (name + suffix)]
    if name == "ollama" and sys.platform == "darwin":
        candidates.append(Path("/Applications/Ollama.app/Contents/Resources/ollama"))
    for exe in candidates:
        if _executable(exe):
            return str(exe)
    return shutil.which(name, path=_path())


def _child_env() -> dict[str, str]:
    # Keep the environment minimal but retain Windows DLL, profile and cache locations.
    keys = ["HOME", "TMPDIR", "LANG", "USER", "SSL_CERT_FILE"]
    if sys.platform == "win32":
        keys += ["SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "USERPROFILE",
                 "APPDATA", "LOCALAPPDATA", "TEMP", "TMP", "PROGRAMFILES", "PROGRAMDATA"]
    return {"PATH": _path(), **{key: os.environ[key] for key in keys if key in os.environ}}


def _remotion_command(root: Path) -> list[str] | None:
    modules = root / "node_modules"
    if sys.platform != "win32":
        cli = modules / ".bin/remotion"
        return [str(cli)] if _executable(cli) else None
    # npm creates a shell script and a .cmd shim. Invoke the declared JavaScript
    # entry via node.exe so Windows paths never pass through cmd.exe.
    node = _tool("node")
    package = modules / "@remotion/cli"
    try:
        info = json.loads((package / "package.json").read_text(encoding="utf-8"))
        entry = info.get("bin") if isinstance(info, dict) else None
        if isinstance(entry, dict):
            entry = entry.get("remotion")
        if not node or not isinstance(entry, str):
            return None
        cli = (package / entry).resolve()
        if (cli.is_relative_to(package.resolve()) and cli.is_relative_to(modules.resolve())
                and cli.is_file()):
            return [node, str(cli)]
    except (OSError, ValueError, RuntimeError):
        pass
    return None


def _configured_source(project: str) -> str:
    key = _SOURCES[project]
    raw = os.environ.get(key) or dotenv_values(BASE_DIR / ".env", interpolate=False).get(key)
    return (raw or "").strip()


def source_dir(project: str) -> Path | None:
    """An explicit path always takes precedence, even if it is stale."""
    if project not in _SOURCES:
        return None
    try:
        raw = _configured_source(project)
        if raw:
            path = Path(raw).expanduser()
            if path.is_absolute() and path.is_dir():
                return path
        else:
            path = _root() / project
            if not _root().is_symlink() and github_checkout.managed(project, path):
                return path
    except (ValueError, RuntimeError, OSError):
        pass
    return None


def _source_available(project: str) -> bool:
    try:
        path = _root() / project
        return (not _configured_source(project) and not path.exists() and not path.is_symlink()
                and not _root().is_symlink() and not _root().parent.is_symlink())
    except (ValueError, RuntimeError, OSError):
        return False


def can_install(project: str) -> bool:
    if project in _SOURCES:
        return _source_available(project) and bool(_tool("uv"))
    if project == "remotion":
        return bool(_tool("npm") and _tool("node"))
    return project in _PYTHON and bool(_tool("uv"))


def installed(project: str) -> bool:
    if project == "vieneu-turbo":
        return podcast_python() is not None
    if project == "ollama":
        return bool(_tool("ollama"))
    if project in _SOURCES:
        path = source_dir(project)
        entry = "main.py" if project == "comfyui" else "app/asgi.py"
        return bool(path and _executable(venv_executable(path / ".venv")) and (path / entry).is_file())
    if project in ("piper", "vieneu"):
        return project in available_voices()
    if project == "remotion":
        return bool(_remotion_command(_root() / project))
    cli = {"webui": "open-webui", "iopaint": "iopaint"}
    return project in cli and _executable(venv_executable(_root() / project, cli[project]))


def can_start(project: str) -> bool:
    proc = _services.get(project)
    return project in _PORTS and (not proc or proc.returncode is not None) and installed(project)


async def _spawn(argv: list[str], cwd: Path, **env: str) -> asyncio.subprocess.Process:
    # Child programs do not need NovaCut credentials, proxy or package index overrides.
    safe = _child_env()
    safe.update(env)
    try:
        return await asyncio.create_subprocess_exec(
            *argv, cwd=cwd, env=safe, start_new_session=os.name == "posix", stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
        )
    except (OSError, ValueError):
        raise QueueError("Không mở được chương trình. Kiểm tra tệp thực thi và quyền truy cập.") from None


async def _stop(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    # uv, npm and service wrappers can launch workers. All our children have
    # a private POSIX session, so a shutdown never targets NovaCut's group.
    with suppress(ProcessLookupError):
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGTERM)
        else:
            proc.terminate()
    try:
        await asyncio.wait_for(proc.wait(), timeout=5)
        return
    except TimeoutError:
        if os.name != "posix":
            with suppress(ProcessLookupError):
                proc.kill()
    finally:
        # The wrapper may exit first, leaving a worker that ignored SIGTERM.
        if os.name == "posix":
            with suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
    await proc.wait()


async def _run(argv: list[str], cwd: Path, step: str) -> None:
    proc = await _spawn(argv, cwd, UV_CACHE_DIR=str(BASE_DIR / ".runtime/uv-cache"),
                        UV_PYTHON_INSTALL_DIR=str(BASE_DIR / ".runtime/python"))
    try:
        if await asyncio.wait_for(proc.wait(), timeout=1800):
            raise QueueError(f"{step} thất bại. Kiểm tra kết nối, dung lượng đĩa và phiên bản hệ điều hành.")
    except TimeoutError:
        raise QueueError(f"{step} quá thời gian. Kiểm tra mạng rồi thử lại.") from None
    finally:
        await _stop(proc)


async def _install_python(project: str, path: Path, progress: Progress) -> None:
    uv = _tool("uv")
    if not uv:
        raise QueueError("Cần uv để cài công cụ Python. Chạy lại trình khởi động NovaCut.")
    version, package = _PYTHON[project]
    python = venv_executable(path)
    progress(10, f"Chuẩn bị môi trường Python {version} riêng.")
    if not (path / "pyvenv.cfg").is_file():
        if path.exists() and any(path.iterdir()):
            raise QueueError("Thư mục cài đặt đã có dữ liệu khác. Kiểm tra trước khi thử lại.")
        await _run([uv, "--no-config", "venv", "--python", version, str(path)], path.parent, "Tạo môi trường")
    if not _executable(python):
        raise QueueError("Môi trường Python riêng bị thiếu hoặc hỏng.")
    if project in ("vieneu", "vieneu-turbo"):
        # The import is available before the separate model fetch finishes.
        # An interrupted download must remain ineligible until a successful retry.
        (path / _PENDING).touch()
    progress(28, f"Đang cài {package}.")
    if project == "vieneu-turbo":
        pip = [uv, "--no-config", "pip", "install", "--python", str(python)]
        await _run([*pip, *_TURBO_DEPS], path, "Cài thư viện đọc tiếng Việt")
        await _run([*pip, "--no-deps", package], path, "Cài VieNeu Turbo")
        check = [str(python), "-I", "-B", "-X", "utf8", "-c", _TURBO_CHECK]
        progress(60, "Đang tải mô hình VieNeu Turbo và bộ giải mã MOSS.")
        await _run([*check, "download"], path, "Tải VieNeu Turbo và MOSS")
        progress(90, "Đang thử hai giọng Podcast khi ngoại tuyến.")
        await _run([*check, "check"], path, "Kiểm tra hai giọng ngoại tuyến")
        (path / _TURBO_MARKER).touch()
        (path / _PENDING).unlink()
        return
    # IOPaint 1.6 ships Gradio 4 and an older Typer extension.
    compat = ["numpy<2", "typer<0.16", "click<8.2", "pydantic<2.11"] if project == "iopaint" else []
    await _run([uv, "--no-config", "pip", "install", "--python", str(python), package, *compat],
               path, "Cài gói Python")
    if project == "piper":
        progress(70, "Đang tải và kiểm tra giọng tiếng Việt của Piper.")
        # The Python package name differs across Piper distributions.
        module = "piper_tts"
        if not _isolated_python("piper", module) and _isolated_python("piper", "piper"):
            module = "piper"
        voices = path / "voices"
        voices.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path) as stage:
            await _run([str(python), "-I", "-m", f"{module}.download_voices", "--data-dir", stage, _VOICE],
                       path, "Tải giọng Piper")
            model = Path(stage) / f"{_VOICE}.onnx"
            config = model.with_suffix(".onnx.json")
            if not model.is_file() or not model.stat().st_size or not config.is_file() or not config.stat().st_size:
                raise QueueError("Thiếu mô hình hoặc cấu hình giọng Piper. Thử tải lại.")
            await _run([str(python), "-I", "-m", module, "-m", str(model), "-f", "test.wav",
                        "--", "Xin chào."], Path(stage), "Kiểm tra giọng Piper")
            sample = Path(stage) / "test.wav"
            if not sample.is_file() or sample.stat().st_size <= 44:
                raise QueueError("Piper không tạo được âm thanh mẫu. Kiểm tra lại mô hình.")
            config.replace(voices / config.name)
            model.replace(voices / model.name)
    elif project == "vieneu":
        progress(70, "Đang tải và kiểm tra mô hình VieNeu v3 Nano.")
        script = ('from vieneu import Vieneu; voice = Vieneu(mode="v3nano"); '
                  'audio = voice.infer("Xin chào.", voice="Minh Quân"); assert len(audio) > 0')
        await _run([str(python), "-I", "-c", script],
                   path, "Tải mô hình VieNeu v3 Nano")
        (path / _PENDING).unlink()
    else:
        progress(90, "Đang kiểm tra chương trình vừa cài.")
        await _run([str(venv_executable(path, "open-webui" if project == "webui" else "iopaint")), "--help"],
                   path, "Kiểm tra chương trình")


def _npm_command(npm: str, node: str) -> list[str]:
    # Some Python wheels flatten the npm symlink into a broken relative script.
    # Use the original CLI under node_modules for those wheels and for npm.cmd.
    folder = Path(npm).parent
    for base in (folder, folder.parent / "lib", folder / "lib"):
        cli = base / "node_modules/npm/bin/npm-cli.js"
        if cli.is_file():
            return [node, str(cli)]
    return [npm]


async def _install_remotion(path: Path, progress: Progress) -> None:
    npm, node = _tool("npm"), _tool("node")
    if not npm or not node:
        raise QueueError("Cần Node.js và npm để cài Remotion.")
    path.mkdir(exist_ok=True)
    manifest = path / "package.json"
    if not manifest.exists():
        if any(path.iterdir()):
            raise QueueError("Thư mục Remotion đã có dữ liệu khác. Kiểm tra trước khi thử lại.")
        manifest.write_text(json.dumps({"name": "novacut-remotion", "private": True}), encoding="utf-8")
    else:
        try:
            info = json.loads(manifest.read_text(encoding="utf-8"))
            if (not isinstance(info, dict) or info.get("name") != "novacut-remotion"
                    or info.get("private") is not True):
                raise ValueError
        except ValueError:
            raise QueueError("Không thể cài đè lên dự án Node.js khác. Kiểm tra thư mục Remotion.") from None
    progress(15, "Đang cài Remotion và React trong thư mục riêng.")
    command = _npm_command(npm, node)
    prefix = [] if sys.platform == "win32" else ["--prefix", str(path)]
    await _run([*command, "install", *prefix, "--no-audit", "--no-fund",
                "--ignore-scripts", "--save-exact", *_REMOTION], path, "Cài Remotion")
    progress(75, "Đang chuẩn bị trình duyệt để dựng video.")
    command = _remotion_command(path)
    if not command:
        raise QueueError("Không tìm thấy lệnh Remotion. Kiểm tra Node.js và cài lại Remotion.")
    await _run([*command, "browser", "ensure"], path, "Cài trình duyệt Remotion")


async def _install_source(project: str, path: Path, progress: Progress) -> None:
    uv = _tool("uv")
    if not uv:
        raise QueueError("Cần uv để cài công cụ Python. Chạy lại trình khởi động NovaCut.")
    if not _source_available(project):
        raise QueueError("Đã có thư mục hoặc cấu hình riêng. NovaCut sẽ giữ nguyên dữ liệu này.")
    progress(10, "Đang đối chiếu từng tệp với bản GitHub đã xác minh.")
    with tempfile.TemporaryDirectory(dir=path.parent, prefix=f".{project}-") as tmp:
        stage = Path(tmp) / "source"
        stage.mkdir(mode=0o700)
        # A cancelled to_thread keeps running. Finish extraction before removing its directory.
        unpack = asyncio.create_task(asyncio.to_thread(github_checkout.unpack, project, stage))
        try:
            await asyncio.shield(unpack)
        except asyncio.CancelledError:
            await asyncio.gather(unpack, return_exceptions=True)
            raise
        progress(32, "Đang chuẩn bị môi trường Python 3.12 riêng.")
        venv = stage / ".venv"
        await _run([uv, "--no-config", "venv", "--relocatable", "--python", "3.12", str(venv)],
                   stage, "Tạo môi trường")
        python = venv_executable(venv)
        if not _executable(python):
            raise QueueError("Không tạo được môi trường Python riêng.")
        progress(45, "Đang cài thư viện theo danh sách chính thức của dự án.")
        args = [uv, "--no-config", "pip", "install", "--python", str(python)]
        if project == "moneyprinter":
            args.extend(["--overrides", "requirements-security.txt"])
        await _run([*args, "-r", "requirements.txt"], stage, "Cài thư viện")
        if not _source_available(project):
            raise QueueError("Đã có thư mục hoặc cấu hình khác. NovaCut sẽ giữ nguyên dữ liệu này.")
        stage.rename(path)


async def install(project: str, progress: Progress) -> None:
    if project not in _PYTHON and project not in _SOURCES and project != "remotion":
        raise QueueError("Công cụ này cần được cài từ trang chính thức.", 400)
    proc = _services.get(project)
    if project in _busy or (proc and proc.returncode is None):
        raise QueueError("Công cụ đang chạy. Thử lại sau khi dừng.")
    _busy.add(project)
    try:
        path = _root() / project
        if _root().is_symlink() or _root().parent.is_symlink() or path.is_symlink():
            raise QueueError("Thư mục cài đặt phải nằm trong NovaCut.")
        path.parent.mkdir(parents=True, exist_ok=True)
        if project == "remotion":
            await _install_remotion(path, progress)
        elif project in _SOURCES:
            await _install_source(project, path, progress)
        else:
            await _install_python(project, path, progress)
        if not installed(project):
            raise QueueError("Cài đặt chưa đầy đủ. Kiểm tra cấu hình cục bộ rồi thử lại.")
        progress(100, "Đã cài công cụ trên máy.")
    except (OSError, ValueError):
        raise QueueError("Không ghi được thư mục cài đặt. Kiểm tra quyền truy cập và dung lượng đĩa.") from None
    finally:
        _busy.discard(project)


def _command(project: str) -> tuple[list[str], Path, dict[str, str]]:
    path = _root() / project
    port = str(_PORTS[project])
    bind = ["--host", _HOST, "--port", port]
    if project == "ollama" and (exe := _tool("ollama")):
        return [exe, "serve"], BASE_DIR / ".runtime", {"OLLAMA_HOST": f"{_HOST}:{port}"}
    if project == "iopaint":
        return [str(venv_executable(path, "iopaint")), "start", "--model", "lama", "--device", "cpu", *bind], path, {}
    if project == "webui":
        return [str(venv_executable(path, "open-webui")), "serve", *bind], path, {"DATA_DIR": str(path / "data")}
    if source := source_dir(project):
        python = str(venv_executable(source / ".venv"))
        if project == "comfyui":
            return [python, "main.py", "--listen", _HOST, "--port", port, "--disable-all-custom-nodes"], source, {}
        from .github_video import check_moneyprinter_config
        check_moneyprinter_config(source)
        return [python, "-m", "uvicorn", "app.asgi:app", *bind], source, {}
    raise QueueError("Chưa tìm thấy chương trình. Kiểm tra cài đặt và cấu hình cục bộ.")


async def _listening(port: int) -> bool:
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(_HOST, port), timeout=1)
        writer.close()
        await writer.wait_closed()
        return True
    except OSError:
        return False


async def start(project: str, progress: Progress) -> None:
    if project not in _PORTS:
        raise QueueError("Công cụ này không có dịch vụ để khởi động.", 400)
    if project in _busy or not can_start(project):
        raise QueueError("Công cụ đang chạy hoặc chưa được cài và cấu hình đầy đủ.")
    _busy.add(project)
    try:
        port = _PORTS[project]
        if await _listening(port):
            raise QueueError(f"Cổng {port} đã được dùng. Hãy kiểm tra kết nối trước khi mở lại.")
        argv, cwd, env = _command(project)
        progress(15, f"Đang mở dịch vụ cục bộ trên cổng {port}.")
        proc = await _spawn(argv, cwd, **env)
        _services[project] = proc
        try:
            for _ in range(600):
                if proc.returncode is not None:
                    raise QueueError("Dịch vụ đã dừng. Kiểm tra cấu hình và mô hình đã cài.")
                if await _listening(port) and proc.returncode is None:
                    progress(100, f"Đã mở dịch vụ trên {_HOST}:{port}.")
                    return
                await asyncio.sleep(1)
            raise QueueError("Dịch vụ chưa phản hồi sau 10 phút. Kiểm tra kết nối và mô hình rồi thử lại.")
        except BaseException:
            _services.pop(project, None)
            await _stop(proc)
            raise
    finally:
        _busy.discard(project)


async def close_services() -> None:
    services = list(_services.values())
    _services.clear()
    await asyncio.gather(*(_stop(proc) for proc in services))
