#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""公共 UI 组件与设计令牌 —— 放在这里是为了避免 main_window 与 pages 循环导入。"""

from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont

# ── 设计令牌 ───────────────────────────────────────
K = {
    "bg": "#F5F6F8", "card": "#FFFFFF", "line": "#E8EAEF",
    "text": "#1A1D24", "muted": "#7A8296", "faint": "#A8B0C0",
    "blue": "#2E6CF6", "blue_bg": "#EEF3FF",
    "green": "#128C4B", "green_bg": "#E4F6EC",
    "amber": "#B26A00", "amber_bg": "#FDF3E2",
    "red": "#C0341D", "red_bg": "#FDECEA",
    "gray_bg": "#EFF1F5", "purple": "#6B3FA0", "purple_bg": "#F2ECFB",
}

_FAM = None


def set_family(name):
    global _FAM
    _FAM = name


def pick_font() -> str:
    """跨平台字体探测；找不到就退回 Tk 默认族。"""
    want = ["Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC",
            "Noto Sans CJK SC", "Source Han Sans SC", "WenQuanYi Micro Hei"]
    try:
        have = set(tkfont.families())
    except Exception:
        have = set()
    for w in want:
        if w in have:
            return w
    try:
        return tkfont.nametofont("TkDefaultFont").actual("family")
    except Exception:
        return "TkDefaultFont"


def F(size=10, bold=False):
    fam = _FAM or "TkDefaultFont"
    return (fam, size, "bold") if bold else (fam, size)


class Pill(tk.Label):
    """状态胶囊。"""

    TONES = {
        "gray": ("gray_bg", "muted"), "blue": ("blue_bg", "blue"),
        "green": ("green_bg", "green"), "amber": ("amber_bg", "amber"),
        "red": ("red_bg", "red"), "purple": ("purple_bg", "purple"),
    }

    def __init__(self, master, text="", tone="gray", **kw):
        self._bg, self._fg = self.TONES.get(tone, self.TONES["gray"])
        super().__init__(master, text=text, bg=K[self._bg], fg=K[self._fg],
                         font=F(8, True), padx=7, pady=1, **kw)

    def set(self, text, tone=None):
        if tone:
            self._bg, self._fg = self.TONES.get(tone, self.TONES["gray"])
        self.config(text=text, bg=K[self._bg], fg=K[self._fg])


class Card(tk.Frame):
    """白底卡片，1px 描边模拟圆角卡片的干净边界。"""

    def __init__(self, master, padx=16, pady=14, **kw):
        super().__init__(master, bg=K["card"], highlightbackground=K["line"],
                         highlightthickness=1, bd=0, **kw)
        self.inner = tk.Frame(self, bg=K["card"])
        self.inner.pack(fill="both", expand=True, padx=padx, pady=pady)


def flat_button(master, text, cmd, kind="primary", **kw):
    pal = {"primary": (K["blue"], "#FFFFFF"), "ghost": (K["card"], K["text"]),
           "quiet": (K["card"], K["muted"]), "danger": (K["card"], K["red"])}[kind]
    return tk.Button(master, text=text, command=cmd, bg=pal[0], fg=pal[1],
                     activebackground=pal[0], activeforeground=pal[1],
                     relief="flat", bd=0, font=F(9, True), cursor="hand2",
                     padx=12, pady=5, highlightbackground=K["line"],
                     highlightthickness=1, **kw)


def human_size(n) -> str:
    try:
        n = float(n)
    except (TypeError, ValueError):
        return "-"
    if n <= 0:
        return "0 B"
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return "%.0f %s" % (n, u) if u == "B" else "%.1f %s" % (n, u)
        n /= 1024.0
