#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""上屏（把文字打进当前光标位置）—— 从原 语音输入.py 抽出。"""

from __future__ import annotations

import ctypes
import sys
import time


def _win_clipboard_snapshot():
    """备份 Windows 剪贴板中基于 HGLOBAL 的全部格式（文本、图片 DIB/PNG、文件列表等）。"""
    if sys.platform != "win32":
        return None
    try:
        from ctypes import wintypes
        u32 = ctypes.windll.user32
        k32 = ctypes.windll.kernel32
        k32.GlobalSize.argtypes = [wintypes.HGLOBAL]
        k32.GlobalSize.restype = ctypes.c_size_t
        k32.GlobalLock.argtypes = [wintypes.HGLOBAL]
        k32.GlobalLock.restype = wintypes.LPVOID
        k32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
        k32.GlobalUnlock.restype = wintypes.BOOL
        u32.OpenClipboard.argtypes = [wintypes.HWND]
        u32.OpenClipboard.restype = wintypes.BOOL
        u32.CloseClipboard.restype = wintypes.BOOL
        u32.EnumClipboardFormats.argtypes = [wintypes.UINT]
        u32.EnumClipboardFormats.restype = wintypes.UINT
        u32.GetClipboardData.argtypes = [wintypes.UINT]
        u32.GetClipboardData.restype = wintypes.HANDLE

        if not u32.OpenClipboard(None):
            return None
        try:
            items = []
            fmt = 0
            while True:
                fmt = u32.EnumClipboardFormats(fmt)
                if not fmt:
                    break
                h = u32.GetClipboardData(fmt)
                if not h:
                    continue
                size = k32.GlobalSize(h)
                if not size:
                    continue  # 非 HGLOBAL 句柄（如纯 CF_BITMAP）跳过
                ptr = k32.GlobalLock(h)
                if not ptr:
                    continue
                try:
                    items.append((int(fmt), ctypes.string_at(ptr, size)))
                finally:
                    k32.GlobalUnlock(h)
            return items
        finally:
            u32.CloseClipboard()
    except Exception:
        return None


def _win_clipboard_restore(items) -> bool:
    """把快照中的各剪贴板格式写回剪贴板；成功后 HGLOBAL 所有权移交系统。"""
    if sys.platform != "win32" or items is None:
        return False
    try:
        from ctypes import wintypes
        u32 = ctypes.windll.user32
        k32 = ctypes.windll.kernel32
        k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
        k32.GlobalAlloc.restype = wintypes.HGLOBAL
        k32.GlobalLock.argtypes = [wintypes.HGLOBAL]
        k32.GlobalLock.restype = wintypes.LPVOID
        k32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
        k32.GlobalUnlock.restype = wintypes.BOOL
        k32.GlobalFree.argtypes = [wintypes.HGLOBAL]
        k32.GlobalFree.restype = wintypes.HGLOBAL
        u32.OpenClipboard.argtypes = [wintypes.HWND]
        u32.OpenClipboard.restype = wintypes.BOOL
        u32.EmptyClipboard.restype = wintypes.BOOL
        u32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
        u32.SetClipboardData.restype = wintypes.HANDLE
        u32.CloseClipboard.restype = wintypes.BOOL
        u32.GetForegroundWindow.restype = wintypes.HWND

        # 优先写入 CF_UNICODETEXT(13)，保证核心纯文本先落进剪贴板；
        # 使用真实窗口句柄打开剪贴板，避免 OpenClipboard(NULL) 下所有权丢失导致写回失败。
        fg_hwnd = u32.GetForegroundWindow()
        ordered = sorted(items, key=lambda x: 0 if x[0] == 13 else 1)
        all_ok = True
        if not u32.OpenClipboard(fg_hwnd if fg_hwnd else None):
            return False
        try:
            if not u32.EmptyClipboard():
                return False
            for fmt, data in ordered:
                hmem = k32.GlobalAlloc(0x0042, max(1, len(data)))  # GMEM_MOVEABLE|GMEM_ZEROINIT
                if not hmem:
                    all_ok = False
                    continue
                ptr = k32.GlobalLock(hmem)
                if not ptr:
                    k32.GlobalFree(hmem)
                    all_ok = False
                    continue
                if data:
                    ctypes.memmove(ptr, data, len(data))
                k32.GlobalUnlock(hmem)
                if not u32.SetClipboardData(fmt, hmem):
                    # SetClipboardData 失败时不接管内存所有权，必须自己释放并标记失败
                    k32.GlobalFree(hmem)
                    all_ok = False
            # 有任何格式写回失败则返回 False，让调用方退回 pyperclip 纯文本兜底恢复
            return all_ok
        finally:
            u32.CloseClipboard()
    except Exception:
        return False


def press_backspace(count: int) -> bool:
    """模拟 Backspace 删除光标前 count 个字符，供流式识别纠错撤掉旧文本。"""
    try:
        count = int(count)
    except Exception:
        return False
    if count <= 0:
        return True
    try:
        from pynput import keyboard
        ctrl = keyboard.Controller()
        for _ in range(count):
            ctrl.press(keyboard.Key.backspace)
            ctrl.release(keyboard.Key.backspace)
        return True
    except Exception:
        return False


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
        saved_clip = None
        if cfg.get("restore_clipboard", True):
            saved_clip = _win_clipboard_snapshot()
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
        if saved_clip is not None or saved is not None:
            def restore():
                time.sleep(0.35)
                try:
                    # 仅当剪贴板仍是本次写入的识别文字时才还原；
                    # 用户中途又复制了新内容时保留新内容，不覆盖回去。
                    if pyperclip.paste() != text:
                        return
                    if saved_clip is not None and _win_clipboard_restore(saved_clip):
                        return
                    if saved is not None:
                        pyperclip.copy(saved)
                except Exception:
                    pass
            import threading
            threading.Thread(target=restore, daemon=True).start()

    inject.backspace = press_backspace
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
