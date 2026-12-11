#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""配置与路径 —— 从原 语音输入.py 抽出，去掉对 GUI 的依赖。

零硬编码：
  * 所有路径由 __file__ 推导
  * 配置目录优先跟随程序目录（便携），不可写时退到用户目录
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
from pathlib import Path

APP_NAME = "语音输入"
APP_DIR = Path(__file__).resolve().parent.parent      # 项目根（voice 的上一级）
CONFIG_DIR = APP_DIR / "config"
AUDIO_DIR = CONFIG_DIR / "audio"
MODELS_DIR = APP_DIR / "models"
CONFIG_FILE = CONFIG_DIR / "config.json"
HOTWORD_FILE = CONFIG_DIR / "热词.txt"
ICON_FILE = CONFIG_DIR / "icon.ico"
LOG_FILE = CONFIG_DIR / "运行日志.txt"
PRESS_SOUND = AUDIO_DIR / "press.wav"
RELEASE_SOUND = AUDIO_DIR / "release.wav"

SAMPLE_RATE = 16000

DEFAULT_CONFIG = {
    "hotkey": "f9",
    "trigger_mode": "hold",
    "output_mode": "whole",
    "stream_interval_ms": 600,
    "threads": "auto",
    "mic_device": "",
    "language": "auto",
    "close_action": "tray",
    "sound_enabled": True,
    "restore_clipboard": True,
    "paste_delay_ms": 150,
    "min_audio_sec": 0.35,
    "hotword_threshold": 0.84,
    "hotword_enabled": True,
    "log_text": False,
    "max_record_sec": 120,
    # 当前使用的模型 id（对应 models.json）。
    # 故意留空：首次启动必须由用户手动选择，而不是替用户默认挑一个。
    # 选过之后会记住，之后启动直接沿用。
    "model_offline": "",
    "model_streaming": "",
    # 勾选后启动程序即自动加载模型并开麦克风
    "auto_start_engine": False,
    # 关闭窗口时收进托盘而不是退出
    "tray_enabled": True,
    # 暂停 / 启用（托盘菜单可切换）
    "enabled": True,
    # 模型管理器的模型根目录（空 = 自动推导为 <项目>/models）
    "models_root": "",
}

_CFG_PATH = None


def config_path() -> Path:
    global _CFG_PATH
    if _CFG_PATH:
        return _CFG_PATH
    for cand in (CONFIG_FILE, _user_config_path()):
        try:
            cand.parent.mkdir(parents=True, exist_ok=True)
            probe = cand.parent / ".w"
            probe.write_bytes(b"1")
            probe.unlink()
            _CFG_PATH = cand
            return cand
        except Exception:
            continue
    _CFG_PATH = CONFIG_FILE
    return _CFG_PATH


def _user_config_path() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CONFIG_HOME")
    if not base:
        home = os.environ.get("HOME") or os.environ.get("USERPROFILE")
        base = str(Path(home) / (".config" if os.name != "nt" else "AppData/Local")) if home else str(Path.home())
    return Path(base) / APP_NAME / "config.json"


def ensure_dirs():
    for d in (CONFIG_DIR, AUDIO_DIR, MODELS_DIR):
        try:
            d.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    p = config_path()
    if p.is_file():
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                cfg.update(raw)
        except Exception:
            pass
    # 迁移老版本：models/sensevoice 与 models/paraformer-stream 是默认布局
    if not cfg.get("models_root"):
        cfg["models_root"] = str(MODELS_DIR)
    return cfg


def save_config(cfg: dict) -> None:
    p = config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


# ── 麦克风设备解析（原逻辑保留，只是搬家） ──────────────────────
def cfg_mic_device(cfg):
    """把配置里的设备名解析成 sounddevice 能用的索引。

    存名字而不是索引：索引会随插拔/驱动更新变化。
    名字找不到时退回系统默认设备（None）。
    """
    want = ((cfg or {}).get("mic_device") or "").strip()
    if not want:
        return None
    try:
        import sounddevice as sd
        devices = sd.query_devices()
    except Exception:
        return None
    for i, d in enumerate(devices):
        if d.get("max_input_channels", 0) > 0 and d.get("name", "") == want:
            return i
    for i, d in enumerate(devices):
        if d.get("max_input_channels", 0) > 0 and want.lower() in d.get("name", "").lower():
            return i
    return None


def list_input_devices() -> list:
    out = []
    try:
        import sounddevice as sd
        for d in sd.query_devices():
            if d.get("max_input_channels", 0) <= 0:
                continue
            name = (d.get("name") or "").strip()
            if name and name not in out:
                out.append(name)
    except Exception:
        pass
    return out


# ── 日志 ────────────────────────────────────────────────
_log_lock = None


def log(msg: str) -> None:
    global _log_lock
    import threading
    if _log_lock is None:
        _log_lock = threading.Lock()
    line = "[%s] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    with _log_lock:
        try:
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            _rotate()
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(line)
        except Exception:
            pass


def _rotate(max_bytes=2 * 1024 * 1024, keep=3):
    try:
        if LOG_FILE.is_file() and LOG_FILE.stat().st_size > max_bytes:
            for i in range(keep - 1, 0, -1):
                src = LOG_FILE.with_name(LOG_FILE.name + ".%d" % i)
                dst = LOG_FILE.with_name(LOG_FILE.name + ".%d" % (i + 1))
                if src.is_file():
                    src.replace(dst)
            LOG_FILE.replace(LOG_FILE.with_name(LOG_FILE.name + ".1"))
    except Exception:
        pass
