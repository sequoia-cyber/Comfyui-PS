# -*- coding: utf-8 -*-
"""
图片工坊 · 桌面客户端（pythonw 运行，无控制台、无浏览器标签页）

- 原生独立窗口（pywebview / Edge WebView2），自带任务栏图标
- 启动零弹窗：Studio(8199) 与 ComfyUI(8188) 全部隐藏拉起，页面内联提示状态
- 单实例：再次双击 = 唤起已有窗口
- 托盘常驻：关闭窗口收进托盘继续运行；托盘菜单：打开 / 开机自启（默认关闭）/ 退出
- 静默启动：`--tray` 只驻留托盘不显示窗口（供开机自启使用）
- 自检：`--selftest` 启动窗口 4 秒后自动退出（开发验证用）
"""
import ctypes
import json
import os
import subprocess
import sys
import threading
import time
import socket
import urllib.request
import winreg
from pathlib import Path

STUDIO = Path(__file__).resolve().parent
ROOT = STUDIO.parent
PY = ROOT / "ComfyUI-PS" / "ComfyUI-aki-v1.5" / "python" / "python.exe"
COMFY = ROOT / "ComfyUI-PS" / "ComfyUI-aki-v1.5"
PORT_STUDIO = 8199
PORT_COMFY = 8188
PORT_ACTIVATE = 8198
URL = "http://127.0.0.1:8199/"
APP_TITLE = "图片工坊"
ICON_PATH = STUDIO / "app.ico"
STATE_FILE = STUDIO / "launcher_state.json"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "ComfyUIPictureStudio"

CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008

# ---------------------------------------------------------------- 基础工具
def port_open(port, host="127.0.0.1", timeout=0.35):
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


def load_state():
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_state(st):
    try:
        STATE_FILE.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


# ---------------------------------------------------------------- 后台服务
def ensure_studio():
    if port_open(PORT_STUDIO):
        return True
    spawn_hidden([str(PY), "-u", str(STUDIO / "server.py")],
                 cwd=STUDIO, log=str(STUDIO / "studio.log"))
    for _ in range(48):          # 最多等 12 秒
        time.sleep(0.25)
        if port_open(PORT_STUDIO):
            return True
    return False


def ensure_comfy():
    if port_open(PORT_COMFY):
        return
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


# ---------------------------------------------------------------- 单实例
def activate_existing():
    """已有实例在跑 → 通知它把窗口拿出来，自己退出。"""
    try:
        s = socket.create_connection(("127.0.0.1", PORT_ACTIVATE), timeout=0.8)
        s.sendall(b"show")
        s.close()
        return True
    except OSError:
        return False


def start_activator(on_show):
    def serve():
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            srv.bind(("127.0.0.1", PORT_ACTIVATE))
            srv.listen(4)
        except OSError:
            return
        while True:
            try:
                conn, _ = srv.accept()
                data = conn.recv(16)
                conn.close()
                if b"show" in data:
                    on_show()
            except Exception:
                continue
    threading.Thread(target=serve, daemon=True).start()


# ---------------------------------------------------------------- 开机自启
def autostart_enabled():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, RUN_NAME)
            return True
    except OSError:
        return False


def set_autostart(enable):
    pyw = str(PY.with_name("pythonw.exe"))
    cmd = '"%s" "%s" --tray' % (pyw, Path(__file__).resolve())
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if enable:
                winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(k, RUN_NAME)
                except FileNotFoundError:
                    pass
    except OSError:
        pass


# ---------------------------------------------------------------- 图标
def set_window_icon(hwnd):
    """给 WinForms 窗口换上 app.ico（任务栏 / Alt-Tab 显示自己的图标）。"""
    try:
        user32 = ctypes.windll.user32
        IMAGE_ICON, LR_LOADFROMFILE = 1, 0x10
        WM_SETICON, ICON_SMALL, ICON_BIG = 0x0080, 0, 1
        for size in (ICON_SMALL, ICON_BIG):
            h = user32.LoadImageW(None, str(ICON_PATH), IMAGE_ICON, 0, 0, LR_LOADFROMFILE)
            if h:
                user32.SendMessageW(hwnd, WM_SETICON, size, h)
    except Exception:
        pass



# ---------------------------------------------------------------- 页面 API（自定义标题栏三键）
_WIN = {"win": None, "hide": None, "max": False}


class WinApi:
    """暴露给页面的 window.pywebview.api；只暴露这几个方法，内部状态放模块级字典（避免被 pywebview 递归扫描）。"""
    def win_min(self):
        try:
            _WIN["win"].minimize()
        except Exception:
            pass
        return True

    def win_toggle_max(self):
        try:
            if _WIN["max"]:
                _WIN["win"].restore()
                _WIN["max"] = False
            else:
                _WIN["win"].maximize()
                _WIN["max"] = True
        except Exception:
            pass
        return _WIN["max"]

    def win_close(self):
        cb = _WIN["hide"]
        if cb:
            cb()
        return True

    def win_is_max(self):
        return _WIN["max"]


# ---------------------------------------------------------------- 主流程
def main():
    if "--selftest" not in sys.argv and activate_existing():
        return

    ok_studio = ensure_studio()
    ensure_comfy()

    import webview

    html_fallback = (
        "<!doctype html><meta charset='utf-8'><meta http-equiv='refresh' content='3'>"
        "<body style='margin:0;font-family:Segoe UI,Microsoft YaHei,sans-serif;background:#05060d;"
        "color:#f5f7fc;display:flex;align-items:center;justify-content:center;height:100vh'>"
        "<div style='text-align:center;max-width:420px;padding:28px 34px;border-radius:28px;"
        "background:rgba(14,16,30,.55);border:1px solid rgba(255,255,255,.22)'>"
        "<h2 style='font-weight:650'>图片工坊正在启动…</h2>"
        "<p style='color:#b9c1d6;font-size:14px'>后台服务（Studio 8199）还没就绪，3 秒后自动重试。"
        "若一直停在这里，请查看 studio\\studio.log。</p></div></body>"
    )
    api = WinApi()
    window = webview.create_window(
        APP_TITLE,
        URL if ok_studio else None,
        html=None if ok_studio else html_fallback,
        width=1360, height=880, min_size=(960, 640),
        background_color="#05060d",
        frameless=True, easy_drag=False,
        js_api=api,
        text_select=True,
    )
    _WIN["win"] = window

    state = {"quitting": False, "tray": None}

    def show_window():
        try:
            window.show()
            window.restore()
        except Exception:
            pass

    def hide_to_tray():
        # 关闭 = 收进托盘继续运行（只提示一次，记在 launcher_state.json）
        try:
            window.hide()
        except Exception:
            pass
        st = load_state()
        if not st.get("tray_hint_shown") and state["tray"] is not None:
            st["tray_hint_shown"] = True
            save_state(st)
            try:
                state["tray"].notify("图片工坊仍在后台运行，点托盘图标可重新打开。", APP_TITLE)
            except Exception:
                pass

    _WIN["hide"] = hide_to_tray

    def on_closing():
        if state["quitting"]:
            return True
        hide_to_tray()
        return False

    def quit_app():
        state["quitting"] = True
        try:
            if state["tray"] is not None:
                state["tray"].stop()
        except Exception:
            pass
        try:
            window.destroy()
        except Exception:
            pass

    def after_start():
        # 换任务栏图标
        def apply_icon():
            time.sleep(0.35)
            try:
                hwnd = ctypes.windll.user32.FindWindowW(None, APP_TITLE)
                if hwnd:
                    set_window_icon(hwnd)
            except Exception:
                pass
        threading.Thread(target=apply_icon, daemon=True).start()

        # 单实例唤起
        start_activator(lambda: threading.Thread(target=show_window, daemon=True).start())

        # 托盘
        try:
            import pystray
            from PIL import Image

            def make_menu():
                return pystray.Menu(
                    pystray.MenuItem("打开图片工坊", lambda icon, item: threading.Thread(target=show_window, daemon=True).start(), default=True),
                    pystray.MenuItem("开机自启（静默进托盘）", lambda icon, item: set_autostart(not autostart_enabled()), checked=lambda item: autostart_enabled()),
                    pystray.MenuItem("退出", lambda icon, item: quit_app()),
                )

            img = Image.open(ICON_PATH)
            icon = pystray.Icon("comfyui_studio", img, APP_TITLE, menu=make_menu())
            state["tray"] = icon
            icon.run_detached()
        except Exception:
            state["tray"] = None

        # 静默启动：不显示主窗口，只驻留托盘
        if "--tray" in sys.argv:
            try:
                window.hide()
            except Exception:
                pass
        if "--selftest" in sys.argv:
            threading.Thread(target=lambda: (time.sleep(4), quit_app()), daemon=True).start()
            print("SELFTEST_READY studio=%s comfy=%s" % (port_open(PORT_STUDIO), port_open(PORT_COMFY)), flush=True)

    window.events.closing += on_closing
    try:
        window.events.maximized += lambda: _WIN.__setitem__("max", True)
        window.events.restored += lambda: _WIN.__setitem__("max", False)
    except Exception:
        pass
    webview.start(after_start, debug=False)
    if "--selftest" in sys.argv:
        print("SELFTEST_DONE", flush=True)


if __name__ == "__main__":
    main()
