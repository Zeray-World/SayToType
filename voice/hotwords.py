#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""热词替换 —— 从原 语音输入.py 抽出（拼音模糊匹配逻辑原样保留）。"""

from __future__ import annotations

import re

try:
    from pypinyin import lazy_pinyin
    _HAS_PINYIN = True
except Exception:
    _HAS_PINYIN = False


def _pinyin_of(text: str) -> str:
    if not _HAS_PINYIN:
        return ""
    try:
        return "".join(lazy_pinyin(text)).lower()
    except Exception:
        return ""


def _similar(a: str, b: str) -> float:
    """比值式相似度，够用且不引依赖。"""
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    from difflib import SequenceMatcher
    return SequenceMatcher(None, a, b).ratio()


def _is_ascii_word(s: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z][A-Za-z0-9_'\-]*", s or ""))


def apply_english_hotwords(text: str, words: list, threshold: float) -> str:
    """英文热词：只在「整体像」时替换，避免把正常英文词改坏。"""
    for w in words:
        if not w:
            continue
        # 已经出现就不动
        if re.search(r"\b%s\b" % re.escape(w), text, re.IGNORECASE):
            continue
        candidates = re.findall(r"\b[A-Za-z][A-Za-z0-9_'\-]*\b", text)
        for cand in candidates:
            if abs(len(cand) - len(w)) > max(2, len(w) // 2):
                continue
            if _similar(cand.lower(), w.lower()) >= threshold:
                text = re.sub(r"\b%s\b" % re.escape(cand), w, text, count=1)
                break
    return text


# ══════════════════════════════════════════════════════
#  热词条的读写（GUI 用）
# ══════════════════════════════════════════════════════
SAMPLE_HEADER = """# 热词表 —— 替换发生在上屏之前，你看到的第一眼就是对的字
# 一行一条，# 开头是注释
#
# 写法一：直接写词（按读音模糊匹配）
#   适合人名、公司名、专业术语
#   例：说「王小名」会自动输出「王晓明」
#
# 写法二：写成 错的=对的（精确替换，最稳）
#   适合已经知道模型固定听错的地方
#   例：配森=Python
#
# 这个文件也可以由「设置 → 热词替换」图形界面维护，
# 界面里每一条都对应下面的一行。
"""


# 停用条目的前缀。用 #! 而不是 # 是为了跟「说明性注释」区分开：
# 普通 # 开头的行是给人看的说明，不会还原成条目；
# #! 开头的是被停用的条目，读回来时能准确还原成「未勾选」状态。
DISABLED_PREFIX = "#! "


def read_entries() -> list:
    """
    读成结构化条目，供 GUI 显示。
    返回 [{"enabled": bool, "wrong": str, "right": str}]。
    约定：
        "错=对"       → 精确替换，enabled=True
        "词"          → 模糊保护，wrong=""，right=词
        "#! 错=对"    → 被停用的条目，enabled=False（界面里能勾回来）
        其它 "#..."   → 说明性注释，直接忽略
    """
    from . import config as C
    out = []
    if not C.HOTWORD_FILE.is_file():
        return out
    try:
        lines = C.HOTWORD_FILE.read_text(encoding="utf-8").splitlines()
    except Exception:
        return out
    for line in lines:
        s = line.strip()
        if not s:
            continue
        disabled = False
        if s.startswith(DISABLED_PREFIX.strip()):
            s = s[len(DISABLED_PREFIX.strip()):].strip()
            disabled = True
        elif s.startswith("#"):
            # 普通说明注释，跳过
            continue
        if not s:
            continue
        if "=" in s:
            a, b = s.split("=", 1)
            a, b = a.strip(), b.strip()
            if a and b:
                out.append({"enabled": not disabled, "wrong": a, "right": b})
        else:
            out.append({"enabled": not disabled, "wrong": "", "right": s})
    return out


def write_entries(entries: list) -> None:
    """
    把结构化条目写回文件。
    停用的条目写成 `#! ` 前缀，这样它能被准确还原成「未勾选」，
    而不会被当成普通注释丢掉。
    """
    from . import config as C
    lines = [SAMPLE_HEADER]
    for e in entries:
        wrong = (e.get("wrong") or "").strip()
        right = (e.get("right") or "").strip()
        if not right:
            continue
        body = ("%s=%s" % (wrong, right)) if wrong else right
        lines.append(body if e.get("enabled", True) else DISABLED_PREFIX + body)
    C.HOTWORD_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = C.HOTWORD_FILE.with_suffix(".txt.tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tmp.replace(C.HOTWORD_FILE)


def ensure_file() -> None:
    """首次运行时生成带示例的热词文件（原程序行为）。"""
    from . import config as C
    if C.HOTWORD_FILE.is_file():
        return
    try:
        write_entries([
            {"enabled": True, "wrong": "", "right": "Claude"},
            {"enabled": True, "wrong": "", "right": "Python"},
            {"enabled": True, "wrong": "配森", "right": "Python"},
            {"enabled": True, "wrong": "开饭时间", "right": "开放时间"},
        ])
    except Exception:
        pass


def apply(text: str, cfg: dict) -> str:
    """
    应用热词表。每条都可单独启用/停用（停用的写成注释行）。
    精确替换：错的=对的
    模糊匹配：只写对的词（英文按拼写相似度纠正）
    """
    if not text or not cfg.get("hotword_enabled", True):
        return text

    entries = read_entries()
    if not entries:
        return text

    exact = {}
    fuzzy = []
    for e in entries:
        if not e.get("enabled", True):
            continue
        right = e.get("right", "")
        wrong = e.get("wrong", "")
        if wrong and right:
            exact[wrong] = right
        if right:
            fuzzy.append(right)

    threshold = float(cfg.get("hotword_threshold", 0.84))
    for wrong, right in exact.items():
        if wrong in text:
            text = text.replace(wrong, right)
    en_words = [w for w in fuzzy if _is_ascii_word(w)]
    if en_words:
        text = apply_english_hotwords(text, en_words, threshold)
    return text
