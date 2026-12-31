@echo off
chcp 65001 >nul
title ComfyUI Bridge (delayed start)
rem Wait for ComfyUI to be ready, then start bridge
ping -n 60 127.0.0.1 >nul
set "PY=F:\PS2026 and ComfyUI\ComfyUI-PS\ComfyUI-aki-v1.5\python\python.exe"
"%PY%" -u "F:\PS2026 and ComfyUI\bridge\bridge.py"
