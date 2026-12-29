@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Mutagen Control - Fast-start builder
set "PYTHONUTF8=1"
echo ========================================================
echo   MUTAGEN CONTROL - Fast Startup (one-folder)
echo ========================================================
echo.
if /I not "%OS%"=="Windows_NT" goto :error
if not exist "app.py" goto :error

if not exist ".venv\Scripts\python.exe" (
  where py >nul 2>nul
  if not errorlevel 1 (
    py -3.12 -m venv .venv 2>nul || py -3 -m venv .venv
  ) else (
    python -m venv .venv
  )
  if errorlevel 1 goto :error
)
".venv\Scripts\python.exe" -c "import sys; assert sys.version_info[:2] == (3, 12), f'Python 3.12 required, found {sys.version}. Please use Python 3.12.'"
if errorlevel 1 goto :error
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt -r requirements-build.txt
if errorlevel 1 goto :error
".venv\Scripts\python.exe" -m compileall -q app.py src/mutaui/services/performance.py src/mutaui/services/monitoring.py src/mutaui/services/async_recorder.py src/mutaui/adapters/mutagen_client.py src/mutaui/services/insights.py src/mutaui/services/endpoint_inspector.py src/mutaui/services/server_groups.py src/mutaui/adapters/log_stream.py src/mutaui/services/sync_profiles.py
if errorlevel 1 goto :error
".venv\Scripts\python.exe" scripts/ci/verify_source.py
if errorlevel 1 goto :error
".venv\Scripts\python.exe" -m pytest -q tests --ignore=tests/test_gui_smoke.py
if errorlevel 1 goto :error
".venv\Scripts\python.exe" -c "import PySide6, shiboken6"
if errorlevel 1 goto :error
set "QT_QPA_PLATFORM=offscreen"
".venv\Scripts\python.exe" -m pytest -q tests\test_gui_smoke.py
if errorlevel 1 goto :error
set "QT_QPA_PLATFORM="
if not defined PYINSTALLER_CONFIG_DIR set "PYINSTALLER_CONFIG_DIR=%~dp0build-fast\pyinstaller-config"
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onedir --windowed --noupx --collect-all paramiko --paths "%~dp0src" --name MutagenControl --icon "%~dp0assets\mutagencontrol.ico" --version-file "%~dp0assets\version_info.txt" --distpath "dist-fast" --workpath "build-fast" "%~dp0app.py"
if errorlevel 1 goto :error
if not exist "dist-fast\MutagenControl\MutagenControl.exe" goto :error
echo [SELF-TEST] Checking the packaged EXE without connecting to Mutagen...
set "QT_QPA_PLATFORM=offscreen"
".venv\Scripts\python.exe" scripts\run_self_test.py "dist-fast\MutagenControl\MutagenControl.exe" --isolated-profile --require-project-hooks
if errorlevel 1 goto :error
set "QT_QPA_PLATFORM="

echo.
echo DONE: %CD%\dist-fast\MutagenControl\MutagenControl.exe
echo Copy the entire MutagenControl folder, not just the EXE.
pause
exit /b 0
:error
set "QT_QPA_PLATFORM="
echo [ERROR] Fast build failed; check the output.
pause
exit /b 1
