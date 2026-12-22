@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [1/4] Creating build venv...
    python -m venv .venv
    if errorlevel 1 goto :err
)

echo [2/4] Installing PyInstaller + Pillow...
".venv\Scripts\python.exe" -m pip install -q --upgrade pyinstaller pillow
if errorlevel 1 goto :err

echo [3/4] Generating icon...
".venv\Scripts\python.exe" scripts\make_icon.py
if errorlevel 1 goto :err

echo [4/4] Building dist\PinchZoom.exe ...
".venv\Scripts\pyinstaller.exe" --noconfirm --clean --onefile --name PinchZoom ^
    --icon "build\PinchZoom.ico" ^
    --add-data "vendor\scrcpy-server-v3.1.jar;vendor" ^
    run_pinchzoom.py
if errorlevel 1 goto :err

echo.
echo [OK] Built: dist\PinchZoom.exe
echo      Run "dist\PinchZoom.exe selftest" to verify.
pause
exit /b 0

:err
echo.
echo [ERROR] Build failed. See the output above.
pause
exit /b 1
