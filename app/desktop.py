"""Local desktop integration. Keep GUI event loops out of API worker threads."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import webbrowser


def _dialog_commands(folder: bool, title: str):
    if sys.platform == "darwin":
        kind = "folder" if folder else "file"
        yield ["osascript", "-e", f'POSIX path of (choose {kind} with prompt "{title}")']
    elif sys.platform == "win32":
        # The isolated Python bundled by uv may not include Tk. Use Windows Forms
        # first. No user path, title or other request data becomes PowerShell code.
        dialog, prop = ("FolderBrowserDialog", "SelectedPath") if folder else ("OpenFileDialog", "FileName")
        script = (
            "$ErrorActionPreference='Stop'; Add-Type -AssemblyName System.Windows.Forms; "
            "[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false); "
            f"$dialog=New-Object System.Windows.Forms.{dialog}; "
            f"if ($dialog.ShowDialog() -eq 'OK') {{ [Console]::Write($dialog.{prop}) }}"
        )
        yield ["powershell.exe", "-NoProfile", "-NonInteractive", "-STA", "-Command", script]
    else:
        if shutil.which("zenity"):
            yield ["zenity", "--file-selection", "--title", title] + (["--directory"] if folder else [])
        if shutil.which("kdialog"):
            yield ["kdialog", "--title", title, "--getexistingdirectory" if folder else "--getopenfilename"]
    script = (
        "import sys, tkinter as tk; from tkinter import filedialog; "
        "root=tk.Tk(); root.withdraw(); "
        "pick=filedialog.askdirectory if sys.argv[1]=='folder' else filedialog.askopenfilename; "
        "print(pick(title=sys.argv[2]) or ''); root.destroy()"
    )
    yield [sys.executable, "-I", "-X", "utf8", "-c", script, "folder" if folder else "file", title]


def choose_path(*, folder: bool = False) -> Path | None:
    title = "Chọn thư mục lưu tệp" if folder else "Chọn tệp đa phương tiện"
    for command in _dialog_commands(folder, title):
        try:
            proc = subprocess.run(command, capture_output=True, encoding="utf-8", stdin=subprocess.DEVNULL)
        except (OSError, UnicodeError):
            continue
        if proc.returncode == 0:
            result = proc.stdout.rstrip("\r\n")
            return Path(result).resolve() if result else None
        if (command[0] == "osascript" and "(-128)" in proc.stderr) or (
            command[0] in {"zenity", "kdialog"} and proc.returncode == 1 and not proc.stderr.strip()
        ):
            return None
    raise RuntimeError("Không mở được hộp thoại hệ thống. Hãy nhập đường dẫn thư mục hoặc tải tệp từ trình duyệt.")


def reveal_path(path: Path) -> None:
    """Reveal a file or open its directory. Never launch a selected file."""
    path = path.resolve()
    directory = path.is_dir()
    if sys.platform == "win32":
        command = ["explorer.exe", *([] if directory else ["/select,"]), str(path)]
    elif sys.platform == "darwin":
        command = ["open", *([] if directory else ["-R"]), str(path)]
    else:
        command = ["xdg-open", str(path if directory else path.parent)]
    try:
        subprocess.Popen(command)
    except OSError as exc:
        raise RuntimeError(f"Không mở được trình quản lý tệp. Đường dẫn: {path}") from exc


def downloads_directory() -> Path:
    if sys.platform == "win32":
        # FOLDERID_Downloads can point to a different drive or OneDrive.
        try:
            import winreg

            key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as folders:
                value, _ = winreg.QueryValueEx(folders, "{374DE290-123F-4565-9164-39C4925E467B}")
            path = Path(os.path.expandvars(value))
            if path.is_absolute():
                return path
        except (ImportError, OSError, TypeError):
            pass
    elif sys.platform.startswith("linux") and shutil.which("xdg-user-dir"):
        try:
            proc = subprocess.run(["xdg-user-dir", "DOWNLOAD"], capture_output=True, timeout=3, encoding="utf-8")
            path = Path(proc.stdout.rstrip("\r\n"))
            if not proc.returncode and path.is_absolute():
                return path
        except (OSError, UnicodeError, subprocess.TimeoutExpired):
            pass
    return Path.home() / "Downloads"


def open_browser(url: str) -> None:
    if not webbrowser.open(url):
        raise RuntimeError("Không mở được trình duyệt mặc định trên máy.")
