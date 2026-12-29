@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
pushd "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
if not defined UV_CACHE_DIR set "UV_CACHE_DIR=%CD%\.runtime\uv-cache"
if not defined UV_PYTHON_INSTALL_DIR set "UV_PYTHON_INSTALL_DIR=%CD%\.runtime\python"
if not defined UV_LINK_MODE set "UV_LINK_MODE=copy"
set "NOVACUT_UV=%CD%\.runtime\bin\uv.exe"
if exist "%NOVACUT_UV%" goto ready
where.exe uv.exe >nul 2>nul
if not errorlevel 1 (
    set "NOVACUT_UV=uv.exe"
    goto ready
)
if /i "%PROCESSOR_ARCHITECTURE%"=="AMD64" goto download
if /i "%PROCESSOR_ARCHITEW6432%"=="AMD64" goto download
if /i "%PROCESSOR_ARCHITECTURE%"=="ARM64" goto download
echo NovaCut requires 64-bit Windows and x64 applications.
goto failed

:download
echo Downloading and verifying uv for Windows x64...
powershell.exe -NoProfile -NonInteractive -Command ^
 "$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue';" ^
 "[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12;" ^
 "$bin=[IO.Directory]::CreateDirectory((Join-Path $pwd '.runtime\bin')); $tmp=[IO.Directory]::CreateDirectory((Join-Path $bin.FullName ([guid]::NewGuid())));" ^
 "try { $zip=Join-Path $tmp.FullName 'uv.zip';" ^
 "Invoke-WebRequest -UseBasicParsing -Uri 'https://github.com/astral-sh/uv/releases/download/0.14.0/uv-x86_64-pc-windows-msvc.zip' -OutFile $zip -TimeoutSec 180;" ^
 "if ((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash -ne '4599e5fcab7f4eb1c1524c2ead0a95f825971b5d32015cdc22477193b4b7e27f') { throw 'Invalid uv SHA-256. Please retry.' };" ^
 "Expand-Archive -LiteralPath $zip -DestinationPath $tmp.FullName;" ^
 "Move-Item -LiteralPath (Join-Path $tmp.FullName 'uv.exe') -Destination $env:NOVACUT_UV" ^
 "} finally { Remove-Item -LiteralPath $tmp.FullName -Recurse -Force }"
if errorlevel 1 goto failed

:ready
if not exist ".venv\Scripts\python.exe" goto bootstrap
".venv\Scripts\python.exe" -c "import sys; sys.exit(sys.version_info[:2] != (3,12))" 2>nul
if errorlevel 1 goto bootstrap
".venv\Scripts\python.exe" launch.py %*
goto finish

:bootstrap
echo Preparing Python 3.12 for NovaCut...
"%NOVACUT_UV%" run --quiet --no-config --no-project --python 3.12 launch.py %*

:finish
if errorlevel 1 goto failed
popd
exit /b 0

:failed
echo NovaCut could not start. Check the error above, Internet access, and write permissions.
echo Extract the entire folder to a short local path such as C:\NovaCut and try again.
popd
if not defined CI if not defined NOVACUT_SETUP_ONLY pause
exit /b 1
