@echo off
setlocal EnableExtensions
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Run start.cmd first to install dependencies.
    pause
    exit /b 1
)
set "QT_QPA_PLATFORM=offscreen"
for %%S in (1 1.5 2) do (
    ".venv\Scripts\python.exe" scripts/gui_capture.py "preview-%%S" --mode advanced --scale %%S
    if errorlevel 1 goto :error
)
echo Screenshots saved to preview-1, preview-1.5, and preview-2
pause
exit /b 0
:error
echo [ERROR] Could not render demo screenshots.
pause
exit /b 1
