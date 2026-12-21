@echo off
chcp 65001 >nul
cd /d "%~dp0"

python -c "import sys" >nul 2>nul
if errorlevel 1 (
    echo.
    echo [ERROR] Python not found.
    echo Install Python 3.10+ from https://www.python.org/downloads/
    echo and enable "Add python.exe to PATH".
    echo.
    pause
    exit /b 1
)

echo Starting PinchZoom...
python -m pinchzoom
if errorlevel 1 (
    echo.
    echo [ERROR] PinchZoom exited with an error. See the log panel above.
    pause
)
