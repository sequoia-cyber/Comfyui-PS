# -*- coding: utf-8 -*-
"""
图片工坊 · 桌面启动器（pythonw 运行，无控制台窗口）

做三件事：
  1. 静默拉起 Studio 服务（8199）—— 已运行则跳过
  2. 静默拉起 ComfyUI（8188）—— 已运行则跳过（加载 1~2 分钟，页面会自己刷新状态）
  3. 用 Edge 的 app 模式开一个独立窗口（无标签页、无地址栏），像原生软件一样
不再弹任何命令行黑框，也不再往浏览器里塞标签页。
"""
import os
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

STUDIO = Path(__file__).resolve().parent
ROOT = STUDIO.parent
PY = ROOT / "ComfyUI-PS" / "ComfyUI-aki-v1.5" / "python" / "python.exe"
COMFY = ROOT / "ComfyUI-PS" / "ComfyUI-aki-v1.5"
PORT_STUDIO = 8199
PORT_COMFY = 8188
URL = "http://127.0.0.1:8199/"

EDGE_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]

CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008


def port_open(port, host="127.0.0.1", timeout=0.4):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def spawn_hidden(args, cwd=None, log=None, env=None):
    out = open(log, "ab") if log else subprocess.DEVNULL
    return subprocess.Popen(
        args,
        cwd=str(cwd) if cwd else None,
        stdin=subprocess.DEVNULL,
        stdout=out,
        stderr=subprocess.STDOUT if log else subprocess.DEVNULL,
        creationflags=CREATE_NO_WINDOW,
        close_fds=True,
        env=env,
    )


def ensure_studio():
    if port_open(PORT_STUDIO):
        return True
    spawn_hidden([str(PY), "-u", str(STUDIO / "server.py")],
                 cwd=STUDIO, log=str(STUDIO / "studio.log"))
    for _ in range(48):
        time.sleep(0.25)
        if port_open(PORT_STUDIO):
            return True
    return False


def ensure_comfy():
    if port_open(PORT_COMFY):
        return "already"
    env = os.environ.copy()
    env.update({
        "HF_ENDPOINT": "https://hf-mirror.com",
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "COMFYUI_DISABLE_MANAGER": "1",
        "GIT_TERMINAL_PROMPT": "0",
    })
    spawn_hidden(
        [str(PY), "-s", "-u", "main.py", "--listen", "127.0.0.1",
         "--port", str(PORT_COMFY), "--disable-auto-launch", "--lowvram"],
        cwd=COMFY, log=str(ROOT / "comfyui_studio.log"), env=env,
    )
    return "started"


def launch_window():
    edge = next((p for p in EDGE_CANDIDATES if os.path.exists(p)), None)
    args = None
    if edge:
        profile = STUDIO / "edge_profile"
        profile.mkdir(exist_ok=True)
        args = [
            edge,
            "--app=" + URL,
            "--window-size=1440,940",
            "--user-data-dir=" + str(profile),
            "--no-first-run",
            "--no-default-browser-check",
        ]
    if "--dry" in sys.argv:
        print("window command:", args or "webbrowser")
        return True
    if args:
        try:
            subprocess.Popen(args, creationflags=DETACHED_PROCESS, close_fds=True)
            return True
        except Exception:
            pass
    webbrowser.open(URL)
    return False


def main():
    if "--dry" in sys.argv:
        print("python:", PY.is_file(), "| comfy:", COMFY.is_dir())
        print("ports:", "studio=%s comfy=%s" % (port_open(PORT_STUDIO), port_open(PORT_COMFY)))
        launch_window()
        return
    ensure_studio()
    ensure_comfy()
    launch_window()


if __name__ == "__main__":
    main()
