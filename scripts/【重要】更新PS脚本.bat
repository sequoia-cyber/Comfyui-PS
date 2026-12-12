@echo off
chcp 65001 >nul
title Update WorkBuddy in Photoshop Scripts Menu
echo ============================================================
echo   Update WorkBuddy script in Photoshop menu
echo ============================================================
echo.
echo   Copies the latest version to:
echo   C:\Program Files\Adobe\Adobe Photoshop 2026\Presets\Scripts\WorkBuddy.jsx
echo.
echo   A Windows administrator popup will appear.
echo   Click "Yes" to continue.
echo.

net session >nul 2>&1
if %errorlevel% neq 0 (
    echo Requesting administrator rights...
    timeout /t 2 >nul
    powershell -NoProfile -Command "Start-Process -FilePath 'cmd.exe' -ArgumentList '/c','\"\"%~f0\"\"' -Verb RunAs"
    exit /b 0
)

echo Running as administrator.
echo.

set "SRC=F:\PS2026 and ComfyUI\WorkBuddy.psx.jsx"
set "DST=C:\Program Files\Adobe\Adobe Photoshop 2026\Presets\Scripts\WorkBuddy.jsx"

if not exist "%SRC%" (
    echo [ERROR] Source not found: %SRC%
    echo.
    pause
    exit /b 1
)

copy /Y "%SRC%" "%DST%" >nul
if exist "%DST%" (
    echo [OK] Updated:
    echo      %DST%
    echo.
    echo ------------------------------------------------------------
    echo   1. Completely close Photoshop (all windows)
    echo   2. Reopen Photoshop
    echo   3. File ^> Scripts ^> WorkBuddy
    echo ------------------------------------------------------------
) else (
    echo [ERROR] Copy failed.
)

echo.
pause
