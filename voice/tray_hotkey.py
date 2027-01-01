#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
系统托盘 + 全局热键 —— 对齐原 语音输入.py 的行为。

托盘：
  * 用 config/icon.ico 作底图（就是原程序那个 ICO），右下角叠加状态色点
  * 菜单：打开主界面 / 暂停·启用 / 退出
  * 状态点颜色与原程序一致：待机绿、录音红、识别黄、出错灰

热键：
  * 支持 f1~f24、功能键名、单字母数字
  * 漏帧自愈：任何键 release 都尝试复位；按住超时视为卡死
"""

from __future__ import annotations

import threading
import time

from . import config as C

# 键名 → pynput 键对象（惰性构建，避免 import 期就拉起底层钩子）
KEY_NAMES = [("f%d" % i) for i in range(1, 25)] + [
    "space", "tab", "caps_lock", "esc", "enter", "backspace",
    "insert", "delete", "home", "end", "page_up", "page_down",
    "up", "down", "left", "right", "pause", "print_screen",
    "scroll_lock", "num_lock", "menu", "shift", "ctrl", "alt",
]
KEY_MAP = {}


def _build_key_map():
    global KEY_MAP
    if KEY_MAP:
        return KEY_MAP
    from pynput import keyboard
    for name in KEY_NAMES:
        obj = getattr(keyboard.Key, name, None)
        if obj is not None:
            KEY_MAP[name] = obj
    return KEY_MAP


def resolve_key(name):
    """返回 (键对象, 是否合法, 原始值)。非法时不静默假装成功。"""
    from pynput import keyboard
    km = _build_key_map()
    raw = (name or "").strip().lower()
    if not raw:
        return keyboard.Key.f9, False, "空值"
    if raw in km:
        return km[raw], True, ""
    if len(raw) == 1 and raw.isalnum():
        return keyboard.KeyCode.from_char(raw), True, ""
    return keyboard.Key.f9, False, raw


# ══════════════════════════════════════════════════════════
#  托盘
# ══════════════════════════════════════════════════════════
class Tray:
    """
    托盘图标。所有回调都通过 ui_call 排回 Tk 主线程，
    因为 pystray 的菜单回调在它自己的线程里跑。
    """

    DOT = {
        "idle": (44, 200, 100), "rec": (235, 70, 70), "think": (245, 180, 50),
        "error": (150, 150, 150), "loading": (170, 175, 185),
        "bench": (170, 175, 185), "off": (150, 150, 150),
    }

    def __init__(self, ui_call, on_open, on_toggle, on_quit,
                 is_enabled=lambda: True):
        self.ui_call = ui_call
        self.on_open = on_open
        self.on_toggle = on_toggle
        self.on_quit = on_quit
        self.is_enabled = is_enabled
        self.icon = None
        self.state = "loading"

    # ---------- 图像 ----------
    def _fallback_image(self):
        """ICO 缺失时画一个兜底图标，避免托盘空白。"""
        from PIL import Image, ImageDraw
        colors = {"idle": (44, 168, 92), "rec": (229, 72, 77),
                  "think": (240, 170, 40), "error": (140, 140, 140),
                  "loading": (150, 155, 165)}
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.ellipse((3, 3, 61, 61), fill=colors.get(self.state, colors["idle"]))
        d.rounded_rectangle((26, 16, 38, 40), radius=6, fill=(255, 255, 255, 240))
        d.arc((18, 26, 46, 50), start=200, end=340,
              fill=(255, 255, 255, 240), width=3)
        d.line((32, 47, 32, 53), fill=(255, 255, 255, 240), width=3)
        d.line((24, 54, 40, 54), fill=(255, 255, 255, 240), width=3)
        return img

    def image(self):
        """ICO 作底 + 右下角状态点（与原程序一致）。"""
        from PIL import Image, ImageDraw
        base = None
        try:
            if C.ICON_FILE.is_file():
                base = Image.open(str(C.ICON_FILE)).convert("RGBA").resize(
                    (64, 64), Image.LANCZOS)
        except Exception:
            base = None
        if base is None:
            return self._fallback_image()
        img = base.copy()
        d = ImageDraw.Draw(img)
        d.ellipse((44, 44, 62, 62), fill=self.DOT.get(self.state, self.DOT["idle"]),
                  outline=(255, 255, 255, 255), width=2)
        return img

    # ---------- 生命周期 ----------
    def start(self, title: str):
        import pystray

        def _open(icon=None, item=None):
            self.ui_call(self.on_open)

        def _toggle(icon=None, item=None):
            self.ui_call(self.on_toggle)

        def _quit(icon=None, item=None):
            self.ui_call(self.on_quit)

        menu = pystray.Menu(
            pystray.MenuItem("打开主界面", _open, default=True),
            pystray.MenuItem("暂停 / 启用", _toggle,
                             checked=lambda item: self.is_enabled()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("退出", _quit),
        )
        self.icon = pystray.Icon(C.APP_NAME, self.image(), title, menu)
        threading.Thread(target=self.icon.run, daemon=True).start()

    def set_state(self, state: str, label: str = ""):
        self.state = state
        try:
            if self.icon is not None:
                self.icon.icon = self.image()
                if label:
                    self.icon.title = "%s · %s" % (C.APP_NAME, label)
        except Exception:
            pass

    def refresh(self):
        try:
            if self.icon is not None:
                self.icon.icon = self.image()
        except Exception:
            pass

    def stop(self):
        try:
            if self.icon is not None:
                self.icon.stop()
        except Exception:
            pass


# ══════════════════════════════════════════════════════════
#  热键
# ══════════════════════════════════════════════════════════
class Hotkey:
    """
    全局热键监听。
    engine 需要提供：begin_record / end_record / recording / enabled / loading
    """

    HOLD_MAX_SEC = 120.0

    def __init__(self, cfg, engine, log=None):
        self.cfg = cfg
        self.engine = engine
        self.log = log or (lambda m: None)
        self.listener = None
        self.key_down = False
        self.key_pressed_at = 0.0
        self._stop_key = None

    def start(self):
        from pynput import keyboard
        target, ok, bad = resolve_key(self.cfg.get("hotkey", "f9"))
        if not ok:
            self.log("热键「%s」无法识别，已临时改用 f9" % bad)

        def norm(k):
            if isinstance(k, keyboard.KeyCode):
                return k.char.lower() if k.char else None
            return k

        self._stop_key = norm(target)

        def _reset_stuck(reason):
            if self.key_down:
                self.key_down = False
                self.key_pressed_at = 0
                if self.engine.recording:
                    try:
                        self.engine.end_record()
                    except Exception as e:
                        self.log("自动结束录音失败：%s" % e)
                self.log("热键状态已自动复位（%s）" % reason)

        def on_press(key):
            if norm(key) != self._stop_key:
                return
            now = time.time()
            if self.key_down and (now - (self.key_pressed_at or 0)) > self.HOLD_MAX_SEC:
                _reset_stuck("按住超过 %d 秒" % int(self.HOLD_MAX_SEC))
            if self.key_down:
                return
            self.key_down = True
            self.key_pressed_at = now
            if not self.engine.enabled or self.engine.loading:
                return
            if self.cfg.get("trigger_mode", "hold") == "hold":
                if not self.engine.recording:
                    self.engine.begin_record()
            else:
                if self.engine.recording:
                    self.engine.end_record()
                else:
                    self.engine.begin_record()

        def on_release(key):
            # 任何键松开都尝试复位：漏帧时 stop_key 的 release 可能永远收不到
            if norm(key) == self._stop_key:
                if self.key_down:
                    self.key_down = False
                    self.key_pressed_at = 0
                    if self.cfg.get("trigger_mode", "hold") == "hold":
                        if self.engine.recording:
                            self.engine.end_record()
            else:
                if self.key_down and (time.time() - (self.key_pressed_at or 0)) > 0.05:
                    self.key_down = False
                    self.key_pressed_at = 0
                    if self.cfg.get("trigger_mode", "hold") == "hold" and self.engine.recording:
                        self.engine.end_record()

        self.listener = keyboard.Listener(on_press=on_press, on_release=on_release)
        self.listener.daemon = True
        self.listener.start()
        self.log("热键已注册：%s，模式：%s"
                 % (self.cfg.get("hotkey", "f9"),
                    self.cfg.get("trigger_mode", "hold")))
        return ok

    def stop(self):
        try:
            if self.listener is not None:
                self.listener.stop()
        except Exception:
            pass
