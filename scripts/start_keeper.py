# -*- coding: utf-8 -*-
"""把课程窗口调到最前，再以「无窗口、不抢焦点」的方式拉起 zhihuishu_keeper.py。

为什么需要它：守护进程必须等页面在前台才敢动手（后台时 Chromium 会把视频暂停），
而这个脚本自己立刻退出，不会一直占着前台；守护子进程用 DETACHED_PROCESS 拉起，
不会弹控制台窗口、也不会把焦点抢回来。

用法：
    python start_keeper.py --minutes 480
    python start_keeper.py --minutes 60 --probe 8 --min-idle 2
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import subprocess
import sys
import time
from pathlib import Path

user32 = ctypes.windll.user32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    user32.SetProcessDPIAware()

KEEPER = Path(__file__).with_name("zhihuishu_keeper.py")


def find_window(match):
    hits = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(h, _):
        if user32.IsWindowVisible(h):
            n = user32.GetWindowTextLengthW(h)
            if n:
                b = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(h, b, n + 1)
                hits.append((h, b.value))
        return True

    user32.EnumWindows(cb, 0)
    for h, t in hits:
        if all(k in t for k in match):
            return h, t
    for h, t in hits:
        if any(k in t for k in match):
            return h, t
    return None, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=240)
    ap.add_argument("--probe", type=float, default=8)
    ap.add_argument("--min-idle", type=float, default=2, dest="min_idle")
    ap.add_argument("--match", default="智慧树,Edge")
    ap.add_argument("--debug", action="store_true")
    args, _ = ap.parse_known_args()
    match = [s for s in args.match.split(",") if s]

    hwnd, title = find_window(match)
    if not hwnd:
        print(f"没找到标题含 {match} 的窗口，先打开课程页面。")
        return 1

    user32.ShowWindow(hwnd, 3)          # SW_MAXIMIZE，别用 9（会把最大化窗口复原成小窗）
    time.sleep(0.3)
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.4)
    fg = user32.GetForegroundWindow()
    print("foreground ok:", fg == hwnd, "|", title)

    cmd = [sys.executable, str(KEEPER), "--minutes", str(args.minutes),
           "--probe", str(args.probe), "--min-idle", str(args.min_idle),
           "--match", args.match]
    if args.debug:
        cmd.append("--debug")
    flags = 0x00000008 | 0x08000000      # DETACHED_PROCESS | CREATE_NO_WINDOW
    proc = subprocess.Popen(cmd, creationflags=flags, cwd=str(Path.cwd()),
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)
    print("daemon pid", proc.pid)
    print("日志：", Path.cwd() / "keep_playing_v2_log.txt")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
