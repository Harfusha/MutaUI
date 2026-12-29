@echo off
setlocal EnableExtensions
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Missing .venv. Run: uv sync --group mcp --group build
    exit /b 1
)

if not defined PYINSTALLER_CONFIG_DIR set "PYINSTALLER_CONFIG_DIR=%~dp0build-mcp\pyinstaller-config"
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onefile --console --noupx --collect-all mcp --collect-all paramiko --paths src --name MutaUIMCP --distpath dist-mcp --workpath build-mcp scripts\mcp_server.py
exit /b %errorlevel%
