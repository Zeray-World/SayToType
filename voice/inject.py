#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""上屏（把文字打进当前光标位置）—— 从原 语音输入.py 抽出。"""

from __future__ import annotations

import time


def make_injector(cfg: dict):
    """
    返回一个 inject(text) 函数。
    策略：剪贴板写入 → 模拟 Ctrl+V → 按需还原剪贴板。
    这比逐字模拟按键稳得多，中文、emoji、长文本都不怕输入法。
    """
    import pyperclip
    from pynput import keyboard

    ctrl = keyboard.Controller()

    def inject(text: str) -> None:
        if not text:
            return
        saved = None
        if cfg.get("restore_clipboard", True):
            try:
                saved = pyperclip.paste()
            except Exception:
                saved = None
        try:
            pyperclip.copy(text)
        except Exception:
            # 剪贴板被占用时退化为逐字输入
            try:
                for ch in text:
                    ctrl.type(ch)
                return
            except Exception:
                return
        delay = max(0, int(cfg.get("paste_delay_ms", 150))) / 1000.0
        time.sleep(delay)
        try:
            with ctrl.pressed(keyboard.Key.ctrl):
                ctrl.press("v")
                ctrl.release("v")
        except Exception:
            try:
                for ch in text:
                    ctrl.type(ch)
            except Exception:
                pass
        if saved is not None:
            def restore():
                time.sleep(0.35)
                try:
                    pyperclip.copy(saved)
                except Exception:
                    pass
            import threading
            threading.Thread(target=restore, daemon=True).start()

    return inject


def has_text_caret() -> bool:
    """
    当前前台窗口有没有文本光标。用来避免在桌面/资源管理器里乱粘贴。
    只在 Windows 上有意义；其他平台一律返回 True（不拦）。
    """
    import sys
    if sys.platform != "win32":
        return True
    try:
        import ctypes
        from ctypes import wintypes

        class GUITHREADINFO(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("flags", wintypes.DWORD),
                ("hwndActive", wintypes.HWND),
                ("hwndFocus", wintypes.HWND),
                ("hwndCapture", wintypes.HWND),
                ("hwndMenuOwner", wintypes.HWND),
                ("hwndMoveSize", wintypes.HWND),
                ("hwndCaret", wintypes.HWND),
                ("rcCaret", wintypes.RECT),
            ]

        u = ctypes.windll.user32
        hwnd = u.GetForegroundWindow()
        if not hwnd:
            return False
        tid = u.GetWindowThreadProcessId(hwnd, None)
        info = GUITHREADINFO()
        info.cbSize = ctypes.sizeof(info)
        if not u.GetGUIThreadInfo(tid, ctypes.byref(info)):
            return True
        cls = ""
        try:
            buf = ctypes.create_unicode_buffer(256)
            u.GetClassNameW(hwnd, buf, 256)
            cls = buf.value
        except Exception:
            pass
        if cls in ("Progman", "WorkerW", "Shell_TrayWnd"):
            return False
        return bool(info.hwndCaret or info.hwndFocus)
    except Exception:
        return True
