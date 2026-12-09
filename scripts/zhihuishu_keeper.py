# -*- coding: utf-8 -*-
"""智慧树（zhihuishu）网课守护进程 —— 不抢鼠标、自动续播、自动答题、自动下一节。

判定方式：读播放器左下角那颗按钮的图标（❚❚=在播 / ▶=已暂停），不看画面有没有变化，
所以静止的 PPT 页不会被误判成卡住、不会「越点越停」。

关键点（踩过的坑，别改回去）：
  · 控制条 3 秒不动鼠标就隐藏；探测时把光标挪进画面抖一下让它显形，读完放回原处。
  · 页面一滚动/弹窗一出一收，控制条整体上下移动几十像素，所以不能写死坐标：
    每次先找「进度条那条灰色轨道」的 y，再按轨道推算播放键/下一节键（play_pt/next_pt）。
  · 一节播完平台不会自动跳，而是从头重放；必须检测「进度从 ≥85% 突然掉回 0 且标题没变」
    并点「下一节」，否则会在同一节循环一整晚。
  · 播到一定位置会弹「AI助教小智出题」，不答就点不了关闭（提示「未做答的弹题不能关闭」），
    要按卡片实际位置点单选框 + 底部「关闭」。
  · 只用真实鼠标点击（Chromium 没有可用子窗口，PostMessage 无效），且窗口必须在前台。

用法：
    python zhihuishu_keeper.py --minutes 480
    python zhihuishu_keeper.py --probe 8 --min-idle 2 --debug
停：F9 暂停/继续，F10 退出，或在工作目录建 stop_keep_playing.txt。
日志/诊断图写在当前工作目录。
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import sys
import time
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageGrab

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    user32.SetProcessDPIAware()

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = Path.cwd()
LOG = HERE / "keep_playing_v2_log.txt"
STOP_FLAG = HERE / "stop_keep_playing.txt"
SHOT = HERE / "keep_playing_v2_stuck.png"

MATCH = ["智慧树", "Edge"]                    # 窗口标题要同时包含的关键词（--match 可改）

ICON_BOX = (0.0172, 0.9211, 0.0292, 0.9459)   # 旧版式残留，仅兜底
PLAY_POS = (0.0224, 0.9335)                   # 旧版式残留，仅兜底
NEXT_POS = (0.0588, 0.9353)                   # 旧版式残留，仅兜底
BAR_BAND = (0.0, 0.8850, 0.7800, 0.9000)      # 旧版式残留，仅兜底
PLAYER_W = 0.906
MODAL_BOX = (0.32, 0.245, 0.68, 0.285)        # 弹题弹窗的白色标题条
MODAL_CARD = (0.255, 0.232, 0.745, 0.870)     # 弹题卡片整块（找不到卡片时兜底）
CLOSE_POS = (0.500, 0.826)                    # 弹窗底部「关闭」（答题后它才会真的关）
MODAL_X = (0.717, 0.265)                      # 弹窗右上角 X
PROMPT_X = (0.617, 0.459)                     # 「未做答不能关闭」提示框的 X
OPT_A = (0.342, 0.562)                        # 单选题 A 选项圆环（兜底）
HOVER = (0.35, 0.45)                          # 抖光标的位置
FALLBACK = [
    ("空格", None, None),
    ("点画面中央", 0.4310, 0.5320),
]

VK_F9, VK_F10 = 0x78, 0x79


def log(msg: str) -> None:
    line = f"[{datetime.now():%H:%M:%S}] {msg}"
    print(line, flush=True)
    try:
        with LOG.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("dwTime", wt.DWORD)]


def idle_seconds() -> float:
    li = LASTINPUTINFO()
    li.cbSize = ctypes.sizeof(li)
    user32.GetLastInputInfo(ctypes.byref(li))
    return (kernel32.GetTickCount() - li.dwTime) / 1000.0


def find_window():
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
        if all(k in t for k in MATCH):
            return h, t
    for h, t in hits:                      # 浏览器换了（Chrome/Firefox）也能兜住
        if any(k in t for k in MATCH):
            return h, t
    return None, None


def pid_of(hwnd: int) -> int:
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def hotkey_down(vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def cursor_pos():
    p = wt.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


class CursorWatch:
    """这台机器上 GetLastInputInfo 不准，改用「光标有没有被挪过」判断人在不在用。"""

    def __init__(self):
        self.pos = cursor_pos()
        self.last_move = time.time()

    def moved(self) -> bool:
        c = cursor_pos()
        if c != self.pos:
            self.pos = c
            self.last_move = time.time()
            return True
        return False

    def quiet_for(self, sec: float) -> bool:
        return time.time() - self.last_move >= sec


class Player:
    def __init__(self, hwnd: int):
        self.hwnd = hwnd
        self.pid = pid_of(hwnd)
        self.refresh()

    def refresh(self):
        c = wt.RECT()
        user32.GetClientRect(self.hwnd, ctypes.byref(c))
        p = wt.POINT(0, 0)
        user32.ClientToScreen(self.hwnd, ctypes.byref(p))
        self.ox, self.oy, self.W, self.H = p.x, p.y, c.right, c.bottom

    def box(self, rel):
        x0, y0, x1, y1 = rel
        return (self.ox + int(x0 * self.W), self.oy + int(y0 * self.H),
                self.ox + int(x1 * self.W), self.oy + int(y1 * self.H))

    def pt(self, fx, fy):
        return self.ox + int(fx * self.W), self.oy + int(fy * self.H)

    def is_foreground(self) -> bool:
        fg = user32.GetForegroundWindow()
        return bool(fg) and pid_of(fg) == self.pid

    def owned_at(self, x, y) -> bool:
        h = user32.WindowFromPoint(wt.POINT(x, y))
        return bool(h) and pid_of(h) == self.pid

    def cursor(self):
        p = wt.POINT()
        user32.GetCursorPos(ctypes.byref(p))
        return p.x, p.y

    def click(self, x, y):
        cx, cy = self.cursor()
        user32.SetCursorPos(x - 6, y - 4)   # 先落偏一点再到位，避免被当成拖动
        time.sleep(0.05)
        user32.SetCursorPos(x, y)
        time.sleep(0.15)
        user32.mouse_event(0x0002, 0, 0, 0, 0)
        time.sleep(0.06)
        user32.mouse_event(0x0004, 0, 0, 0, 0)
        time.sleep(0.12)
        user32.SetCursorPos(cx, cy)

    def tap_space(self):
        user32.keybd_event(0x20, 0, 0, 0)
        time.sleep(0.05)
        user32.keybd_event(0x20, 0, 2, 0)

    # ---------- 让控制条显形 ----------
    def poke(self):
        cx, cy = self.cursor()
        x, y = self.pt(*HOVER)
        user32.SetCursorPos(x, y)
        time.sleep(0.06)
        user32.SetCursorPos(x + 6, y + 5)
        time.sleep(0.06)
        user32.SetCursorPos(x, y)
        time.sleep(0.55)
        return cx, cy

    def blue_y(self):
        """控制条那条进度轨道的 y（屏幕坐标）；控制条藏着时返回 None"""
        x0, y0, x1, y1 = self.box((0.12, 0.78, 0.62, 0.97))
        im = ImageGrab.grab(bbox=(x0, y0, x1, y1), all_screens=True).convert("RGB")
        px = im.load()
        w, h = im.size
        best_y, best_n = -1, 0
        for y in range(h):
            n = 0
            for x in range(0, w, 4):
                r, g, b = px[x, y]
                grey = 185 <= r <= 205 and abs(r - g) < 8 and abs(g - b) < 8
                blue = b > 150 and b - r > 60
                if grey or blue:
                    n += 1
            if n > best_n:
                best_n, best_y = n, y
        if best_y < 0 or best_n < 0.6 * (len(range(0, w, 4))):
            return None
        return y0 + best_y

    def icon(self):
        by = self.blue_y()
        if by is None:
            return None
        box = (self.ox + int(0.014 * self.W), by + 24,
               self.ox + int(0.034 * self.W), by + 58)
        return ImageGrab.grab(bbox=box, all_screens=True).convert("L")

    def play_pt(self):
        by = self.blue_y()
        return None if by is None else (self.ox + int(0.0224 * self.W), by + 51)

    def next_pt(self):
        by = self.blue_y()
        return None if by is None else (self.ox + int(0.0588 * self.W), by + 51)

    def title_fp(self):
        """目录上方那行“第X章 X.X、标题”的指纹，用来判断是不是换了一节"""
        box = (self.ox + int(0.041 * self.W), self.oy + int(0.200 * self.H),
               self.ox + int(0.250 * self.W), self.oy + int(0.221 * self.H))
        im = ImageGrab.grab(bbox=box, all_screens=True).convert("L").resize((12, 3))
        return tuple(im.getdata())

    def click_next(self) -> bool:
        self.poke()
        time.sleep(0.35)
        pt = self.next_pt()
        if not pt:
            return False
        self.click(*pt)
        return True

    def dimmed(self) -> bool:
        """页面被半透明黑罩住（弹窗/提示框在的时候），整块灰度≈127"""
        im = ImageGrab.grab(bbox=self.box(MODAL_BOX), all_screens=True).convert("L")
        px = im.load()
        w, h = im.size
        n = t = 0
        for y in range(0, h, 2):
            for x in range(0, w, 2):
                t += 1
                if 118 <= px[x, y] <= 136:
                    n += 1
        return t > 0 and n / t > 0.5

    def modal_open(self) -> bool:
        """弹题弹窗：中间一条大片纯白；或者整页被压暗（「未做答不能关闭」提示框）"""
        if self.dimmed():
            return True
        im = ImageGrab.grab(bbox=self.box(MODAL_BOX), all_screens=True).convert("RGB")
        w, h = im.size
        px = im.load()
        white = 0
        total = 0
        for yy in range(0, h, 2):
            for xx in range(0, w, 2):
                r, g, b = px[xx, yy]
                total += 1
                if r > 248 and g > 248 and b > 248:
                    white += 1
        return total > 0 and white / total > 0.65

    def find_radios(self, card=None):
        """在弹题卡片里找单选框圆环，返回 [(x, y)]（屏幕坐标，按从上到下）"""
        x0, y0, x1, y1 = card if card else self.box(MODAL_CARD)
        im = ImageGrab.grab(bbox=(x0, y0, x1, y1), all_screens=True).convert("L")
        w, h = im.size
        px = im.load()
        xa, xb = int(0.163 * w), int(0.190 * w)      # 圆环所在的那一窄列
        hits = []
        for y in range(int(0.30 * h), int(0.85 * h)):
            n = sum(1 for x in range(xa, xb) if 168 <= px[x, y] <= 243)
            if n >= 2:
                hits.append(y)
        groups = []
        for y in hits:
            if groups and y - groups[-1][-1] <= 4:
                groups[-1].append(y)
            else:
                groups.append([y])
        out = []
        for g in groups:
            if 6 <= len(g) <= 34:                     # 圆环直径约 18~20 px
                cy = (g[0] + g[-1]) // 2
                if px[(xa + xb) // 2, cy] > 240:      # 圆心必须是白的，排除文字笔画
                    out.append((x0 + (xa + xb) // 2, y0 + cy))
        return out

    def picked_at(self, x, y) -> bool:
        """刚点的那个单选框有没有变蓝（= 已选中）"""
        im = ImageGrab.grab(bbox=(x - 16, y - 16, x + 16, y + 16), all_screens=True).convert("RGB")
        px = im.load()
        blue = 0
        for yy in range(im.size[1]):
            for xx in range(im.size[0]):
                r, g, b = px[xx, yy]
                if b > 140 and b - r > 40:
                    blue += 1
        return blue > 6

    def card_box(self, probe_y=0.27):
        """屏幕中间那块大白卡片的 (左, 上, 右, 下)，拿不到返回 None"""
        x0, y0, x1, y1 = self.box((0.15, 0.15, 0.85, 0.93))
        im = ImageGrab.grab(bbox=(x0, y0, x1, y1), all_screens=True).convert("L")
        px = im.load()
        w, h = im.size
        y = int(probe_y * h)
        cx = w // 2
        if px[cx, y] < 240:
            return None
        l = cx
        while l > 0 and px[l - 1, y] > 240:
            l -= 1
        r = cx
        while r < w - 1 and px[r + 1, y] > 240:
            r += 1
        if r - l < 300:
            return None
        col = min(l + 8, w - 1)
        t = y
        while t > 0 and px[col, t - 1] > 240:
            t -= 1
        b = y
        while b < h - 1 and px[col, b + 1] > 240:
            b += 1
        if b - t < 480:                      # 下沿没扫准（下面也是白的）
            b = min(t + 717, h - 1)
        return (x0 + l, y0 + t, x0 + r, y0 + b)

    def answer_modal(self, pick=0) -> bool:
        """弹题：先关「未做答不能关闭」提示，再点选项，最后点关闭"""
        for attempt in range(4):
            if not self.modal_open():
                return True
            if self.dimmed():
                card = self.card_box(probe_y=0.44)     # 提示框整块白，探针在中间
                if card:
                    l, t, r, b = card
                    log("  先关「未做答」提示框")
                    self.click(r - 61, t + 48)
                    time.sleep(0.9)
            card = self.card_box(probe_y=0.27)
            if not card:
                log("  没找到弹窗卡片，等一下再试")
                time.sleep(0.8)
                continue
            l, t, r, b = card
            if attempt == 2:                       # 可能是多题卡（1/2），翻下一页再答
                log("  翻到下一题再试")
                self.click(l + 531, t + 199)
                time.sleep(1.0)
            radios = self.find_radios(card)
            if radios:
                x, y = radios[pick % len(radios)]
            else:
                x, y = l + 168, t + 332
            self.click(x, y)
            time.sleep(0.7)
            if not self.picked_at(x, y):
                self.click(l + 300, y)               # 不行就点这个选项的文字
                time.sleep(0.7)
            if self.picked_at(x, y):
                log(f"  已选第 {pick % max(len(radios), 1) + 1} 个选项")
            else:
                log("  选项没选中，继续试")
            self.click((l + r) // 2, b - 48)          # 底部「关闭」
            time.sleep(1.2)
            if not self.modal_open():
                return True
            log("  还没关掉，再试一次")
            time.sleep(0.4)
        try:
            ImageGrab.grab(bbox=(self.ox, self.oy, self.ox + self.W, self.oy + self.H),
                           all_screens=True).save(SHOT)
            log(f"  弹窗处理失败，已存 {SHOT.name}")
        except Exception:
            pass
        return False

    def progress(self):
        """蓝线末端（进度点）到轨道右端的比例，0~1；读不到返回 None"""
        by = self.blue_y()
        if by is None:
            return None
        x1 = self.ox + int(0.78 * self.W)
        im = ImageGrab.grab(bbox=(self.ox, by, x1, by + 1), all_screens=True).convert("RGB")
        px = im.load()
        w = im.size[0]
        blues, track = [], []
        for x in range(w):
            r, g, b = px[x, 0]
            if b > 150 and b - r > 60:
                blues.append(x)
            if 185 <= r <= 208 and abs(r - g) < 9 and abs(g - b) < 9:
                track.append(x)
        if len(blues) < 3:
            return 0.0 if track else None
        dot = max(blues)
        right = max(track) if track else w - 1
        if right <= dot + 5:
            return 1.0
        return dot / right

    @staticmethod
    def read(im):
        """返回 'playing' / 'paused' / None"""
        w, h = im.size
        px = im.load()
        cols = [sum(1 for y in range(h) if px[x, y] > 238) for x in range(w)]
        area = sum(cols)
        if area < 8:
            return None
        runs, prev = 0, False
        for v in cols:
            if v > 0 and not prev:
                runs += 1
            prev = v > 0
        return "playing" if runs >= 2 else "paused"

    def state(self, debug=False):
        cx, cy = self.cursor()
        st = None
        for i in range(3):
            x, y = self.pt(*HOVER)
            user32.SetCursorPos(x + 8 * i, y + 6 * i)
            time.sleep(0.06)
            user32.SetCursorPos(x, y)
            time.sleep(0.55 + 0.25 * i)
            im = self.icon()
            st = self.read(im) if im is not None else None
            if st:
                break
            time.sleep(0.2)
        user32.SetCursorPos(cx, cy)
        if debug:
            log(f"  [debug] 按钮状态={st}")
        return st


def main() -> None:
    global MATCH
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=240)
    ap.add_argument("--probe", type=float, default=12, help="每隔多少秒看一次")
    ap.add_argument("--min-idle", type=float, default=1, dest="min_idle",
                    help="你的键鼠空闲多少秒后它才开始干活")
    ap.add_argument("--match", default="智慧树,Edge",
                    help="窗口标题要同时包含的关键词，逗号分隔")
    ap.add_argument("--debug", action="store_true")
    args = ap.parse_args()
    MATCH = [s for s in args.match.split(",") if s]

    hwnd, title = find_window()
    if not hwnd:
        log(f"找不到标题含 {MATCH} 的 Edge 窗口，先打开课程页面再运行。退出")
        return

    p = Player(hwnd)
    log(f"接管 hwnd={hwnd} 客户区 {p.W}x{p.H}｜{title}")
    log("F9=暂停/继续　F10=退出　你一动鼠标它就自动让开")

    if STOP_FLAG.exists():
        try:
            STOP_FLAG.unlink()
        except Exception:
            pass

    deadline = time.time() + args.minutes * 60
    paused = False
    fixes = 0
    last_fix = 0.0
    last_probe = 0.0
    last_beat = time.time()
    unknown = 0
    no_effect = 0
    watch = CursorWatch()
    prev_prog = None
    prev_fp = None
    last_prog_check = 0.0
    last_quiz = 0.0
    quiz_streak = 0

    while time.time() < deadline:
        if hotkey_down(VK_F10) or STOP_FLAG.exists():
            log("收到退出指令，守护结束")
            break
        if hotkey_down(VK_F9):
            paused = not paused
            log("已暂停守护（再按 F9 继续）" if paused else "继续守护")
            time.sleep(0.6)
            continue
        if paused:
            time.sleep(0.5)
            continue

        if not user32.IsWindow(p.hwnd):
            log("窗口已关闭，守护结束")
            break
        if user32.IsIconic(p.hwnd) or not p.is_foreground():
            last_probe = 0
            watch.moved()
            time.sleep(3)
            continue
        if watch.moved():
            last_probe = 0
        if not watch.quiet_for(args.min_idle):
            last_probe = 0
            time.sleep(1.5)
            continue
        if time.time() - last_probe < args.probe:
            time.sleep(1.0)
            continue

        p.refresh()
        if p.modal_open():
            fixes += 1
            if time.time() - last_quiz < 120:
                quiz_streak += 1
            else:
                quiz_streak = 0
            last_quiz = time.time()
            log(f"弹题弹窗 → 第 {fixes} 次处理（本轮第 {quiz_streak + 1} 次）")
            ok = p.answer_modal(quiz_streak)
            log("  弹题已处理，继续播" if ok else "  弹窗还在，下次再试")
            last_probe = time.time()
            last_fix = time.time() - 25
            time.sleep(1.0)
            if ok and p.state() == "paused":
                p.poke()
                pp = p.play_pt()
                if pp:
                    p.click(*pp)
            continue

        st = p.state(args.debug)
        last_probe = time.time()

        if st == "playing":
            unknown = 0
            no_effect = 0
            if time.time() - last_prog_check > 25:
                last_prog_check = time.time()
                pg = p.progress()
                if pg is not None:
                    fp = p.title_fp()
                    if (prev_prog is not None and prev_prog >= 0.85
                            and pg <= 0.06 and fp == prev_fp):
                        fixes += 1
                        log("这一节被从头重放了 → 切下一节")
                        if p.click_next():
                            time.sleep(2.0)
                            st2 = p.state()
                            if st2 == "paused":
                                pp = p.play_pt()
                                if pp:
                                    p.click(*pp)
                        prev_prog, prev_fp = None, p.title_fp()
                        last_fix = time.time()
                        last_probe = time.time()
                        continue
                    prev_prog = pg
                    if pg >= 0.7:
                        prev_fp = fp
            if time.time() - last_beat > 900:
                last_beat = time.time()
                log(f"守护中…已处理 {fixes} 次")
            continue

        if st is None:
            # 读不到图标 = 控制条藏着（最常见）或真有东西挡着；先别乱点
            unknown += 1
            if unknown == 4:
                log("看不到播放键，用力抖一下再读")
                cx, cy = p.cursor()
                hx, hy = p.pt(*HOVER)
                for dx, dy in ((0, 0), (70, 45), (-70, -45), (0, 0), (90, 0), (0, 0)):
                    user32.SetCursorPos(hx + dx, hy + dy)
                    time.sleep(0.16)
                time.sleep(0.6)
                im = p.icon()
                st = p.read(im) if im is not None else None
                user32.SetCursorPos(cx, cy)
                if st:
                    unknown = 0
                    log(f"  读到了：{st}")
                    if st == "playing":
                        continue
                else:
                    log("  还是看不到，本轮先不动（多半只是控制条藏着）")
            if st is None:
                if unknown and unknown % 12 == 0:
                    log("  仍看不到播放键，继续等，不瞎点")
                continue
        else:
            # 明确是 ▶：先看是不是播完了，播完就切下一节，否则点播放
            if time.time() - last_fix < 30:
                continue
            prog = p.progress()
            if prog is None:                      # 控制条可能又藏了，再抖一次
                cx, cy = p.poke()
                prog = p.progress()
                user32.SetCursorPos(cx, cy)
            if args.debug:
                log(f"  [debug] 进度={prog}")
            # 播到头了？或者被从头重放了？（重放会让进度突然掉回 0，永远到不了 100%）
            ended = prog is not None and prog >= 0.95
            replayed = (prog is not None and prog <= 0.06
                        and prev_prog is not None and prev_prog >= 0.85)
            if replayed:
                fp = p.title_fp()
                if fp != prev_fp:
                    replayed = False
                    log("  已经换到下一节了")
                else:
                    log("  这一节被从头重放了 → 切下一节")
            if prog is not None and not (ended or replayed):
                prev_prog = prog
                if prog >= 0.7:
                    prev_fp = p.title_fp()
            if ended or replayed:
                fixes += 1
                if ended:
                    log(f"本节已播完（进度 {prog:.0%}）→ 第 {fixes} 次切下一节")
                p.poke()
                time.sleep(0.3)
                pt = p.next_pt() or p.pt(*NEXT_POS)
                x, y = pt
                if not p.owned_at(x, y):
                    log("  下一节按钮被挡住，跳过")
                    time.sleep(5)
                    continue
                p.click(x, y)
                time.sleep(2.2)
                st2 = p.state(args.debug)
                last_fix = time.time()
                last_probe = time.time()
                if st2 == "paused":
                    pp = p.play_pt()
                    if pp:
                        p.click(*pp)
                    time.sleep(1.6)
                    st2 = p.state(args.debug)
                log(f"  已切到下一节（{st2}）")
                prev_prog = None
                prev_fp = p.title_fp()
                no_effect = 0
                continue

            no_effect += 1
            fixes += 1
            log(f"检测到已暂停 → 第 {fixes} 次点播放")
            p.poke()                      # 先把控制条叫出来，否则第一下只是让它显形
            time.sleep(0.35)
            pt = p.play_pt() or p.pt(*PLAY_POS)
            x, y = pt
            if not p.owned_at(x, y):
                log("  播放键位置被别的窗口挡住，跳过")
                time.sleep(5)
                continue
            p.click(x, y)
            time.sleep(2.3)
            st2 = p.state(args.debug)
            last_fix = time.time()
            last_probe = time.time()
            if st2 == "playing":
                log("  已恢复播放")
                no_effect = 0
                continue
            log(f"  点了没反应（当前 {st2}）")
            p.poke()
            time.sleep(0.4)
            p.click(x, y)
            time.sleep(2.2)
            st2 = p.state(args.debug)
            if st2 == "playing":
                log("  补点一次，已恢复播放")
                no_effect = 0
                last_fix = time.time()
                continue
            if no_effect < 2:
                continue
            log("  连点两次没反应，估计有弹题挡着，走兜底")

        unknown = 0
        no_effect = 0
        done = False
        for name, fx, fy in FALLBACK:
            if not watch.quiet_for(args.min_idle) or not p.is_foreground():
                log("  你回来用电脑了，本轮放弃")
                break
            if fx is None:
                p.tap_space()
            else:
                x, y = p.pt(fx, fy)
                if not p.owned_at(x, y):
                    log(f"  {name} 被别的窗口挡住，跳过")
                    break
                p.click(x, y)
            time.sleep(1.3)
            if p.state() == "playing":
                log(f"  {name} 生效")
                fixes += 1
                done = True
                break
            log(f"  {name} 无效")
        if not done:
            try:
                ImageGrab.grab(bbox=(p.ox, p.oy, p.ox + p.W, p.oy + p.H),
                               all_screens=True).save(SHOT)
                log(f"  兜底全无效，已存 {SHOT.name}，60 秒后再试")
            except Exception as e:
                log(f"  兜底全无效（存图失败：{e}），60 秒后再试")
            time.sleep(60)
        if done:
            last_fix = time.time()
        last_probe = time.time()

    log(f"守护结束：处理 {fixes} 次")


if __name__ == "__main__":
    main()
