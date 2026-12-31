@echo off
chcp 65001 >nul
title ComfyUI Local Server

echo ==============================================
echo   ComfyUI + Photoshop  Local Server
echo ==============================================
echo.

rem --- check if already running ---
netstat -ano | findstr ":8188" | findstr "LISTENING" >nul
if %errorlevel%==0 (
    echo [OK] ComfyUI is already running on port 8188
    echo.
    echo   Browser  : http://127.0.0.1:8188
    echo   Photoshop: File ^> Scripts ^> WorkBuddy Local Redraw
    echo.
    pause
    exit /b 0
)

set "PY=F:\PS2026 and ComfyUI\ComfyUI-PS\ComfyUI-aki-v1.5\python\python.exe"
set "HF_ENDPOINT=https://hf-mirror.com"
set "PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "COMFYUI_DISABLE_MANAGER=1"
set "GIT_TERMINAL_PROMPT=0"

echo [1/2] Starting ComfyUI server...
echo.
echo     Loading models and nodes, please wait...
echo     First run: about 2 minutes. After that: about 20 seconds.
echo.
echo     READY when you see this line:
echo         To see the GUI go to: http://127.0.0.1:8188
echo.

cd /d "F:\PS2026 and ComfyUI\ComfyUI-PS\ComfyUI-aki-v1.5"

rem --- bridge starts 60s later (after ComfyUI is ready) ---
start "ComfyUI Bridge" /MIN "F:\PS2026 and ComfyUI\start_bridge_delayed.bat"

"%PY%" -s -u main.py --listen 127.0.0.1 --port 8188 --disable-auto-launch --lowvram

echo.
echo ComfyUI has exited. Press any key to close.
pause >nul
