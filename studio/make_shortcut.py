# -*- coding: utf-8 -*-
"""在桌面创建「图片工坊」快捷方式（指向 pythonw + app_launcher.pyw，带图标）。"""
import os
import sys

import win32com.client

STUDIO = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(STUDIO)
PYW = os.path.join(ROOT, "ComfyUI-PS", "ComfyUI-aki-v1.5", "python", "pythonw.exe")
DESKTOP = os.path.join(os.environ.get("USERPROFILE", r"C:\Users\Administrator"), "Desktop")
LNK = os.path.join(DESKTOP, "图片工坊.lnk")


def main():
    shell = win32com.client.Dispatch("WScript.Shell")
    link = shell.CreateShortcut(LNK)
    link.TargetPath = PYW
    link.Arguments = '"%s"' % os.path.join(STUDIO, "app_launcher.pyw")
    link.WorkingDirectory = STUDIO
    link.IconLocation = os.path.join(STUDIO, "app.ico") + ",0"
    link.Description = "图片工坊 · 暗房 — ComfyUI 图像工坊（独立窗口，无黑框）"
    link.Save()
    print("shortcut ok:", os.path.exists(LNK), LNK)


if __name__ == "__main__":
    sys.exit(main())
