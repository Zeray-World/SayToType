#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""线程数自动校准 —— 从原 语音输入.py 抽出。"""

from __future__ import annotations

import os
import time


def cpu_fingerprint() -> str:
    try:
        return "%s|%s" % (os.cpu_count(), os.environ.get("PROCESSOR_IDENTIFIER", ""))
    except Exception:
        return "unknown"


def guess_threads() -> int:
    """没有校准数据时，按核心数猜一个，保证立刻能用。"""
    c = os.cpu_count() or 2
    if c <= 2:
        return 1
    if c <= 4:
        return 2
    return 4


def auto_threads(cfg: dict, log=None) -> int:
    fp = cpu_fingerprint()
    cached = cfg.get("_bench") or {}
    if cached.get("cpu") == fp and isinstance(cached.get("chosen"), int):
        if log:
            log("本机已校准，沿用 %d 线程" % cached["chosen"])
        return cached["chosen"]
    g = guess_threads()
    if log:
        log("暂无校准数据，先按 %d 线程启动" % g)
    return g


def benchmark_threads(recognizer_factory, candidates, progress=None) -> dict:
    """
    用同一个音频片段逐个线程数跑一遍，返回 {线程数: 耗时}。
    recognizer_factory(threads) 要返回一个已建好的识别器。
    """
    import numpy as np
    # 1 秒的合成音频足够测出解码速度差异，不需要真实录音
    audio = (np.sin(2 * np.pi * 440 * np.arange(16000) / 16000) * 0.1).astype("float32")
    scores = {}
    for i, t in enumerate(candidates):
        try:
            rec = recognizer_factory(t)
            t0 = time.time()
            st = rec.create_stream()
            st.accept_waveform(16000, audio)
            rec.decode_stream(st)
            scores[t] = time.time() - t0
        except Exception:
            scores[t] = float("inf")
        if progress:
            progress(i + 1, len(candidates), t, scores.get(t))
    return scores


def pick_threads(scores: dict) -> int:
    valid = {k: v for k, v in scores.items() if v != float("inf")}
    if not valid:
        return guess_threads()
    best = min(valid.values())
    # 差距小于 5% 时取线程数少的那个，省 CPU
    close = [k for k, v in valid.items() if v <= best * 1.05]
    return min(close)


def thread_candidates() -> list:
    c = os.cpu_count() or 2
    out = [1, 2]
    if c >= 4:
        out.append(4)
    if c >= 8:
        out.append(8)
    return [x for x in out if x <= c] or [1]
