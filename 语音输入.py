# -*- coding: utf-8 -*-
"""
语音输入工具 —— 按住（或点击）快捷键说话，松开自动上屏
本地识别，不联网。依赖 Python 3.12 + sherpa-onnx。

启动：
    py -3.12 语音输入.py
也可以双击本文件，脚本会自动切换到 3.12 重新启动自己。
"""

import os
import sys

# ============================================================
# 版本守卫：必须用系统 Python 3.12，不用框架自带的
# ============================================================
if sys.version_info[:2] != (3, 12):
    try:
        import subprocess
        exe = sys.executable
        try:
            probe = subprocess.run(
                ["py", "-3.12", "-c", "import sys;print(sys.executable)"],
                capture_output=True, text=True, timeout=15,
            )
            if probe.returncode == 0 and probe.stdout.strip():
                exe = probe.stdout.strip()
        except Exception:
            pass
        subprocess.Popen([exe, os.path.abspath(__file__)] + sys.argv[1:])
    except Exception:
        pass
    sys.exit(0)

import json
import time
import queue
import ctypes
import wave
import random
import threading
import traceback
from ctypes import wintypes
from datetime import datetime

import tkinter as tk
from tkinter import ttk, messagebox, filedialog

import numpy as np
import sounddevice as sd
import pyperclip
import sherpa_onnx
from pynput import keyboard
from pypinyin import lazy_pinyin
from PIL import Image, ImageDraw
import pystray

# ============================================================
# 路径
# ============================================================
APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_DIR = os.path.join(APP_DIR, "config")
AUDIO_DIR = os.path.join(CONFIG_DIR, "audio")
MODEL_DIR = os.path.join(APP_DIR, "models", "sensevoice")
MODEL_FILE = os.path.join(MODEL_DIR, "model.int8.onnx")
TOKENS_FILE = os.path.join(MODEL_DIR, "tokens.txt")

STREAM_DIR = os.path.join(APP_DIR, "models", "paraformer-stream")
STREAM_ENCODER = os.path.join(STREAM_DIR, "encoder.int8.onnx")
STREAM_DECODER = os.path.join(STREAM_DIR, "decoder.int8.onnx")
STREAM_TOKENS = os.path.join(STREAM_DIR, "tokens.txt")

CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")
HOTWORD_FILE = os.path.join(CONFIG_DIR, "热词.txt")
ICON_FILE = os.path.join(CONFIG_DIR, "icon.ico")
PRESS_SOUND = os.path.join(AUDIO_DIR, "press.wav")
RELEASE_SOUND = os.path.join(AUDIO_DIR, "release.wav")
LOG_FILE = os.path.join(CONFIG_DIR, "运行日志.txt")

SAMPLE_RATE = 16000
APP_NAME = "语音输入"
APP_TITLE = "语音输入"

# 现代浅色配色
C_BG = "#f7f8fa"
C_CARD = "#ffffff"
C_BORDER = "#e3e5e8"
C_TEXT = "#1d2129"
C_MUTED = "#86909c"
C_PRIMARY = "#165dff"
C_PRIMARY_L = "#e8f0ff"
C_HOVER = "#eef0f3"

FONT = ("Microsoft YaHei UI", 9)
FONT_S = ("Microsoft YaHei UI", 8)
FONT_B = ("Microsoft YaHei UI", 9, "bold")

DEFAULT_CONFIG = {
    "hotkey": "f9",
    "trigger_mode": "hold",      # hold = 按住说话, toggle = 点击说话
    "output_mode": "whole",      # whole = 整段打印, stream = 流式输出
    "stream_interval_ms": 600,   # 流式模式每多少毫秒识别一次
    "threads": "auto",           # auto 或具体数字
    "language": "auto",
    "close_action": "tray",
    "sound_enabled": True,
    "restore_clipboard": True,
    "paste_delay_ms": 150,
    "min_audio_sec": 0.35,
    "hotword_threshold": 0.84,
    "hotword_enabled": True,
}

KEY_MAP = {
    "f4": keyboard.Key.f4, "f5": keyboard.Key.f5, "f6": keyboard.Key.f6,
    "f7": keyboard.Key.f7, "f8": keyboard.Key.f8, "f9": keyboard.Key.f9,
    "f10": keyboard.Key.f10, "f11": keyboard.Key.f11, "f12": keyboard.Key.f12,
    "caps_lock": keyboard.Key.caps_lock, "right_shift": keyboard.Key.shift_r,
    "right_ctrl": keyboard.Key.ctrl_r, "right_alt": keyboard.Key.alt_r,
    "scroll_lock": keyboard.Key.scroll_lock, "pause": keyboard.Key.pause,
    "insert": keyboard.Key.insert,
}


# ============================================================
# 目录与默认资源
# ============================================================
def ensure_dirs():
    for d in (CONFIG_DIR, AUDIO_DIR):
        os.makedirs(d, exist_ok=True)


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    try:
        if os.path.isfile(CONFIG_FILE):
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                cfg.update(json.load(f))
    except Exception as e:
        log("读取配置失败，用默认值：%s" % e)
    return cfg


def save_config(cfg):
    try:
        ensure_dirs()
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception as e:
        log("保存配置失败：%s" % e)


def log(msg):
    try:
        ensure_dirs()
        try:
            if os.path.getsize(LOG_FILE) > 2 * 1024 * 1024:
                os.remove(LOG_FILE)
        except OSError:
            pass
        line = "[%s] %s\n" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass


def migrate_legacy():
    """把老版本放在根目录的配置和热词挪进 config/。"""
    for old_name, new_path in (("config.json", CONFIG_FILE), ("热词.txt", HOTWORD_FILE)):
        old_path = os.path.join(APP_DIR, old_name)
        try:
            if os.path.isfile(old_path) and not os.path.isfile(new_path):
                os.replace(old_path, new_path)
                log("已迁移旧文件：%s" % old_name)
        except Exception as e:
            log("迁移 %s 失败：%s" % (old_name, e))


def write_wav(path, samples, sr=44100):
    data = (np.clip(samples, -1.0, 1.0) * 32767).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(data.tobytes())


def find_audio(base):
    """按 press / release 找当前生效的音频，wav 和 mp3 都认。"""
    for ext in (".wav", ".mp3"):
        p = os.path.join(AUDIO_DIR, base + ext)
        if os.path.isfile(p):
            return p
    return ""


def make_default_sounds():
    """
    内置默认提示音：代码现场合成，不依赖任何外部文件。
    只要用户已经放了任意格式的同名音频（自己换过的），就绝不覆盖。
    """
    sr = 44100

    def tone(freq, ms, vol=0.35):
        n = int(sr * ms / 1000)
        t = np.linspace(0, ms / 1000, n, endpoint=False)
        wave_data = np.sin(2 * np.pi * freq * t)
        env = np.ones(n)
        fade = max(1, int(n * 0.15))
        env[:fade] = np.linspace(0, 1, fade)
        env[-fade:] = np.linspace(1, 0, fade)
        return wave_data * env * vol

    if not find_audio("press"):
        try:
            s = np.concatenate([tone(880, 45), tone(1320, 45)])
            write_wav(PRESS_SOUND, s, sr)
        except Exception as e:
            log("生成按下音失败：%s" % e)

    if not find_audio("release"):
        try:
            s = np.concatenate([tone(990, 40), tone(660, 70)])
            write_wav(RELEASE_SOUND, s, sr)
        except Exception as e:
            log("生成松开音失败：%s" % e)


def make_default_icon():
    """内置默认托盘图标：蓝色圆底 + 白色麦克风。"""
    if os.path.isfile(ICON_FILE):
        return
    try:
        img = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.ellipse((6, 6, 250, 250), fill=(22, 93, 255, 255))
        d.rounded_rectangle((104, 52, 152, 142), radius=24, fill=(255, 255, 255, 255))
        d.arc((70, 94, 186, 182), start=200, end=340, fill=(255, 255, 255, 255), width=15)
        d.line((128, 166, 128, 202), fill=(255, 255, 255, 255), width=15)
        d.line((98, 206, 158, 206), fill=(255, 255, 255, 255), width=15)
        img.save(ICON_FILE, format="ICO",
                 sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
        log("已生成默认图标")
    except Exception as e:
        log("生成默认图标失败：%s" % e)


def ensure_hotword_file():
    if os.path.isfile(HOTWORD_FILE):
        return
    sample = """# 热词表 —— 替换发生在上屏之前，你看到的第一眼就是对的字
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
# 下面几条是示例，可以删

Claude
Python
配森=Python
开饭时间=开放时间
"""
    try:
        with open(HOTWORD_FILE, "w", encoding="utf-8") as f:
            f.write(sample)
    except Exception as e:
        log("生成热词文件失败：%s" % e)


def load_hotwords():
    fuzzy, exact = [], {}
    try:
        if not os.path.isfile(HOTWORD_FILE):
            return fuzzy, exact
        with open(HOTWORD_FILE, "r", encoding="utf-8") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#"):
                    continue
                if "=" in line:
                    a, b = line.split("=", 1)
                    a, b = a.strip(), b.strip()
                    if a and b:
                        exact[a] = b
                else:
                    fuzzy.append(line)
    except Exception as e:
        log("读取热词失败：%s" % e)
    return fuzzy, exact


# ============================================================
# 声音播放：Windows MCI，零依赖，mp3 / wav 都能放
# ============================================================
_winmm = ctypes.WinDLL("winmm")
_mci_lock = threading.Lock()


def _mci(cmd):
    buf = ctypes.create_unicode_buffer(512)
    err = _winmm.mciSendStringW(cmd, buf, 512, 0)
    return err, buf.value


def play_sound(path):
    if not path or not os.path.isfile(path):
        return

    def run():
        alias = "vsnd%d" % random.randint(100000, 999999)
        ext = os.path.splitext(path)[1].lower()
        type_arg = "type mpegvideo" if ext == ".mp3" else ("type waveaudio" if ext == ".wav" else "")
        try:
            with _mci_lock:
                err, _ = _mci('open "%s" %s alias %s' % (path, type_arg, alias))
                if err != 0:
                    err, _ = _mci('open "%s" alias %s' % (path, alias))
                if err != 0:
                    log("播放失败，打不开音频：%s（代码 %d）" % (path, err))
                    return
                _mci('play %s wait' % alias)
                _mci('close %s' % alias)
        except Exception as e:
            log("播放出错：%s" % e)
            try:
                _mci('close %s' % alias)
            except Exception:
                pass

    threading.Thread(target=run, daemon=True).start()


# ============================================================
# Windows 原生：判断焦点是否有文本插入符
# ============================================================
class GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD),
        ("hwndActive", wintypes.HWND), ("hwndFocus", wintypes.HWND),
        ("hwndCapture", wintypes.HWND), ("hwndMenuOwner", wintypes.HWND),
        ("hwndMoveSize", wintypes.HWND), ("hwndCaret", wintypes.HWND),
        ("rcCaret", wintypes.RECT),
    ]


user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.GetGUIThreadInfo.argtypes = [wintypes.DWORD, ctypes.POINTER(GUITHREADINFO)]
user32.GetGUIThreadInfo.restype = wintypes.BOOL
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int

NON_TEXT_CLASSES = {
    "Progman", "WorkerW", "SHELLDLL_DefView", "CabinetWClass",
    "ExplorerWClass", "DesktopWindowXamlSource",
}


def get_class_name(hwnd):
    if not hwnd:
        return ""
    buf = ctypes.create_unicode_buffer(256)
    n = user32.GetClassNameW(hwnd, buf, 256)
    return buf.value if n else ""


def has_text_caret():
    info = GUITHREADINFO()
    info.cbSize = ctypes.sizeof(GUITHREADINFO)
    if not user32.GetGUIThreadInfo(0, ctypes.byref(info)):
        return True
    if info.hwndCaret:
        return True
    focus = info.hwndFocus or user32.GetForegroundWindow()
    if get_class_name(focus) in NON_TEXT_CLASSES:
        return False
    return True


# ============================================================
# 线程基准
# ============================================================
def cpu_fingerprint():
    ident = os.environ.get("PROCESSOR_IDENTIFIER", "unknown")
    arch = os.environ.get("PROCESSOR_ARCHITECTURE", "unknown")
    return "%s|%s|%d" % (ident, arch, os.cpu_count() or 0)


def thread_candidates():
    """调优时要测的线程档位。核心多的时候不逐个测，挑代表值。"""
    cores = os.cpu_count() or 2
    if cores <= 8:
        return list(range(1, cores + 1))
    pick = [1, 2, 3, 4, 6, 8, cores]
    return sorted(set(pick))


def benchmark_threads(candidates, progress=None):
    """
    用 3 秒合成音频实测各档线程的解码耗时。
    识别是非自回归的，耗时只取决于音频长度和线程数，用噪声测是准的。
    """
    rng = np.random.default_rng(20261126)
    audio = (rng.standard_normal(SAMPLE_RATE * 3) * 0.02).astype(np.float32)
    scores = {}
    for idx, t in enumerate(candidates):
        if progress:
            progress(idx, len(candidates), t)
        rec = None
        try:
            rec = sherpa_onnx.OfflineRecognizer.from_sense_voice(
                model=MODEL_FILE, tokens=TOKENS_FILE, num_threads=t,
                use_itn=True, language="zh", debug=False, provider="cpu",
            )
            st = rec.create_stream()
            st.accept_waveform(SAMPLE_RATE, audio)
            rec.decode_stream(st)
            t0 = time.time()
            for _ in range(3):
                st = rec.create_stream()
                st.accept_waveform(SAMPLE_RATE, audio)
                rec.decode_stream(st)
            scores[t] = (time.time() - t0) / 3
        except Exception as e:
            log("线程 %d 基准失败：%s" % (t, e))
        finally:
            del rec
    return scores


def pick_threads(scores):
    """
    最快的一档；差距 50% 以内一律选线程少的。
    几十毫秒的差别人感知不到（都在 0.3 秒内），
    但 CPU 从 2 核满载变成 4 核满载，功耗会翻倍。
    """
    if not scores:
        return 2
    best = min(scores, key=scores.get)
    limit = scores[best] * 1.5
    for t in sorted(scores):
        if t <= best and scores[t] <= limit:
            return t
    return best


# ============================================================
# 热词替换：上屏之前完成
# ============================================================
def _pinyin_of(text):
    out = []
    for ch in text:
        if "\u4e00" <= ch <= "\u9fff":
            py = lazy_pinyin(ch)
            out.append(py[0] if py else ch)
        else:
            low = ch.lower()
            if low.strip():
                out.append(low)
    return out


def _similar(a, b):
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    import difflib
    return difflib.SequenceMatcher(None, a, b).ratio()


EN_WORD_RE = None


def _is_ascii_word(s):
    return bool(s) and all(c.isascii() for c in s)


def _apply_english_hotwords(text, words, threshold):
    global EN_WORD_RE
    if EN_WORD_RE is None:
        import re
        EN_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9_.+#\-]*")
    for word in words:
        wl = word.lower()
        if len(wl) < 3:
            continue
        for m in reversed(list(EN_WORD_RE.finditer(text))):
            cand = m.group()
            if len(cand) < 3 or cand.lower() == wl:
                continue
            if _similar(cand.lower(), wl) >= threshold:
                text = text[:m.start()] + word + text[m.end():]
                log("英文热词替换：%s -> %s" % (cand, word))
                break
    return text


def apply_hotwords(text, fuzzy_words, exact_map, threshold=0.84):
    if not text:
        return text
    for wrong, right in exact_map.items():
        if wrong in text:
            text = text.replace(wrong, right)
    if not fuzzy_words:
        return text

    en_words = [w for w in fuzzy_words if _is_ascii_word(w)]
    cn_words = [w for w in fuzzy_words if not _is_ascii_word(w)]

    if en_words:
        text = _apply_english_hotwords(text, en_words, max(threshold, 0.85))
    if not cn_words:
        return text

    chars = list(text)
    char_py = _pinyin_of(text)
    if len(chars) != len(char_py):
        return text

    n = len(chars)
    for word in cn_words:
        word_py = _pinyin_of(word)
        wlen = len(word_py)
        if wlen == 0 or wlen > n:
            continue
        best_i, best_score, best_len = -1, 0.0, wlen
        for win in (wlen, wlen - 1, wlen + 1):
            if win <= 0:
                continue
            for i in range(0, n - win + 1):
                score = _similar(char_py[i:i + win], word_py)
                if score > best_score:
                    best_score, best_i, best_len = score, i, win
        if best_i >= 0 and best_score >= threshold:
            origin = "".join(chars[best_i:best_i + best_len])
            if origin != word:
                chars[best_i:best_i + best_len] = list(word)
                text = "".join(chars)
                char_py = _pinyin_of(text)
                chars = list(text)
                n = len(chars)
                log("热词替换：%s -> %s（相似度 %.2f）" % (origin, word, best_score))
    return text


# ============================================================
# 主程序
# ============================================================
class VoiceInputApp:
    def __init__(self):
        ensure_dirs()
        migrate_legacy()
        make_default_sounds()
        make_default_icon()

        self.cfg = load_config()
        ensure_hotword_file()

        self.root = tk.Tk()
        self.root.withdraw()

        self.recording = False
        self.enabled = True
        self.loading = True
        self.busy = False
        self.toggling = False
        self.key_down = False
        self.frames = []
        self.audio_stream = None
        # 音频流健康度：定位「热键响了却一个字都没出」用的
        self.audio_last_frame = 0.0
        self.audio_frame_count = 0
        self.audio_status = ""
        self.audio_status_logged = False
        self.audio_watchdog_busy = False
        self.stream_opened_at = 0.0
        self.rec_start = 0.0
        # 开 / 关 / 查音频流必须串行，否则热键线程和看门狗线程会各开一条流
        self.audio_lock = threading.RLock()
        # 流代际号：每换一条流就 +1，旧流残留回调据此被丢弃
        self.audio_gen = 0
        self.shutting_down = False
        self.recognizer = None
        self.worker = None
        self.tray_icon = None
        self.window = None
        self.hotkey_listener = None
        self.state = "loading"
        self.last_text = ""
        self.ctrl = keyboard.Controller()
        self.threads_used = 0

        # 流式相关
        self.stream_recognizer = None
        self.stream_obj = None
        self.stream_queue = None
        self.stream_sent = ""
        self.stream_last = ""
        self.stream_lock = threading.Lock()
        self.stream_loading = False
        self.stream_stop = False
        self.saved_clipboard = None

        log("程序启动，Python %s" % sys.version.split()[0])

        if not os.path.isfile(MODEL_FILE) or not os.path.isfile(TOKENS_FILE):
            log("模型文件缺失")
            messagebox.showerror(
                APP_NAME,
                "模型文件没有找到：\n\n%s\n\n请确认 model.int8.onnx 和 tokens.txt 都在 models\\sensevoice 目录下。" % MODEL_DIR,
            )
            sys.exit(1)

        self.task_queue = queue.Queue()
        self.start_tray()
        self.start_worker()
        threading.Thread(target=self.load_model, daemon=True).start()
        self.start_hotkey()
        self.start_audio_stream()
        self.start_audio_watchdog()

    # ---------------- 模型 ----------------
    def resolve_threads(self):
        v = self.cfg.get("threads", "auto")
        if isinstance(v, bool):
            return 2
        if isinstance(v, int):
            return max(1, min(v, os.cpu_count() or 4))
        if isinstance(v, str) and v.isdigit():
            return max(1, min(int(v), os.cpu_count() or 4))
        return self.auto_threads()

    def guess_threads(self):
        """没校准数据时，先按核心数猜一个，保证能立刻用。"""
        c = os.cpu_count() or 2
        if c <= 2:
            return 1
        if c <= 4:
            return 2
        return 4

    def auto_threads(self):
        fp = cpu_fingerprint()
        cached = self.cfg.get("_bench") or {}
        if cached.get("cpu") == fp and isinstance(cached.get("chosen"), int):
            log("本机已校准，沿用 %d 线程" % cached["chosen"])
            return cached["chosen"]

        # 没有校准数据：先用估值启动，别让用户干等
        guess = self.guess_threads()
        log("暂无校准数据，先按 %d 线程启动，稍后后台补测" % guess)
        threading.Thread(target=self.silent_bench, daemon=True).start()
        return guess

    def silent_bench(self):
        """
        后台静默补测，写完配置下次启动生效。
        等 20 秒再开始，避开启动瞬间，也降低用户正在说话时抢 CPU 的概率。
        """
        if self.cfg.get("threads", "auto") != "auto":
            return
        time.sleep(20)
        if self.recording:
            time.sleep(20)
        try:
            cores = os.cpu_count() or 2
            cands = [2, 4] if cores >= 4 else list(range(1, cores + 1))
            scores = benchmark_threads(cands)
            chosen = pick_threads(scores)
            detail = ", ".join("%d线程 %.3fs" % (k, v) for k, v in sorted(scores.items()))
            self.cfg["_bench"] = {
                "cpu": cpu_fingerprint(), "cores": cores,
                "chosen": chosen, "detail": detail,
            }
            save_config(self.cfg)
            log("后台校准完成：%s -> %d 线程（下次启动生效）" % (detail, chosen))
        except Exception as e:
            log("后台校准失败：%s" % e)

    def load_model(self):
        try:
            t0 = time.time()
            threads = self.resolve_threads()
            self.recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
                model=MODEL_FILE, tokens=TOKENS_FILE, num_threads=threads,
                use_itn=True, language=self.cfg.get("language", "auto"),
                debug=False, provider="cpu",
            )
            self.threads_used = threads
            self.loading = False
            self.set_state("idle")
            log("模型加载完成，%d 线程，耗时 %.2f 秒" % (threads, time.time() - t0))
        except Exception as e:
            self.loading = False
            self.set_state("error")
            log("模型加载失败：%s\n%s" % (e, traceback.format_exc()))
            messagebox.showerror(APP_NAME, "模型加载失败：\n\n%s" % e)

    # ---------------- 音频输入 ----------------
    def start_audio_stream(self):
        """
        打开麦克风。全程持锁：热键线程和看门狗线程可能在同一瞬间
        都判定「流坏了」而同时调用这里，不加锁就会把同一个设备打开两次，
        两条流一起往 frames 里灌数据，音频被录成两倍时长。
        """
        with self.audio_lock:
            return self._start_audio_stream_locked()

    def _start_audio_stream_locked(self):
        # 上一次的流先彻底关掉，避免句柄泄漏（自愈重开时会反复走这里）
        self._close_audio_stream_locked()

        # 代际号 +1：从这一刻起，旧流残留的回调一律丢弃
        self.audio_gen += 1
        gen = self.audio_gen

        def callback(indata, frames, time_info, status):
            # 关键：被关掉的旧流回调仍会被 PortAudio 触发一会儿，
            # 不挡住的话它会把数据混进 frames，导致音频重复 / 时长翻倍
            if gen != self.audio_gen:
                return
            # status 非空代表溢出 / 设备掉线 / 静音，以前完全没管，
            # 所以「跑久了突然哑掉」在日志里一点痕迹都没有
            if status:
                self.audio_status = str(status)
                if not self.audio_status_logged:
                    self.audio_status_logged = True
                    log("音频流告警：%s" % status)
            self.audio_last_frame = time.time()
            if not self.recording:
                return
            self.audio_frame_count += 1
            self.frames.append(indata.copy())
            # 流式模式下同时把音频丢进队列，由解码线程消费
            if self.stream_queue is not None:
                try:
                    self.stream_queue.put(indata[:, 0].copy())
                except Exception:
                    pass

        try:
            self.audio_stream = sd.InputStream(
                samplerate=SAMPLE_RATE, channels=1, dtype="float32",
                blocksize=1024, callback=callback,
            )
            self.audio_stream.start()
            self.stream_opened_at = time.time()
            self.audio_last_frame = time.time()
            self.audio_status = ""
            self.audio_status_logged = False
            log("麦克风已打开：%s（流#%d）"
                % (sd.query_devices(kind="input")["name"], gen))
            return True
        except Exception as e:
            self.audio_stream = None
            log("麦克风打开失败：%s" % e)
            messagebox.showerror(APP_NAME, "麦克风打不开：\n\n%s" % e)
            return False

    def close_audio_stream(self):
        with self.audio_lock:
            self._close_audio_stream_locked()

    def _close_audio_stream_locked(self):
        st, self.audio_stream = self.audio_stream, None
        # 句柄已摘掉；代际号在 _start... 里递增，旧流的回调到那时才会被挡住。
        # 关闭阶段不递增，避免一次开关就把代际号 +2，语义混乱。
        if st is None:
            return
        try:
            st.stop()
        except Exception:
            pass
        try:
            st.close()
        except Exception:
            pass

    def audio_stream_alive(self):
        """流是否还在跑：句柄还在 + PortAudio 认为它 active。"""
        with self.audio_lock:
            st = self.audio_stream
        if st is None:
            return False
        try:
            return bool(st.active)
        except Exception:
            return False

    def ensure_audio_stream(self, force=False):
        """
        录音前确认音频流可用，不可用就当场重开，而不是录完才发现没数据。
        force=True 用于看门狗：已经判定「没数据了」就强制重开，
        因为僵尸流的句柄往往还自称 active，光看 active 是查不出来的。
        判断和重开必须在同一把锁里完成，否则两个线程会各开一条流。
        """
        with self.audio_lock:
            if not force and self._stream_alive_locked():
                return True
            if force:
                log("音频流长时间无数据，强制重开（状态：%s）"
                    % (self.audio_status or "PortAudio 未报错，属静默停摆"))
            else:
                log("音频流已失效，正在自动重开（上次失效原因：%s）"
                    % (self.audio_status or "未知，可能是设备被其他程序抢占或休眠"))
            ok = self._start_audio_stream_locked()
            if ok and self._stream_alive_locked():
                log("音频流重开成功")
                return True
            log("音频流重开失败，本次录音大概率没有声音")
            return False

    def _stream_alive_locked(self):
        st = self.audio_stream
        if st is None:
            return False
        try:
            return bool(st.active)
        except Exception:
            return False

    def audio_watchdog(self):
        """
        录音期间盯着回调有没有继续送数据。
        摄像头麦 / 远程桌面麦克风被抢占后回调会静默停摆，这里主动重开一次。
        """
        if not self.recording:
            return
        if self.audio_watchdog_busy:
            return
        # 必须从「本次录音开始」和「上次收到音频」里取较晚的那个。
        # 只看 audio_last_frame 会拿到上一次录音甚至几十分钟前的旧时间戳，
        # 导致录音一开始就误判成「846 秒没收到数据」而去重开。
        last = max(self.audio_last_frame or 0, self.rec_start or 0)
        gap = time.time() - last
        # 流刚开的那一秒不判，等它进稳定状态
        if time.time() - self.stream_opened_at < 1.5:
            return
        if gap <= 2.0:
            return
        self.audio_watchdog_busy = True
        try:
            log("录音中 %.1f 秒没有收到音频，尝试重开麦克风" % gap)
            if self.ensure_audio_stream(force=True):
                # 重开成功：从现在重新计时，别让用户刚说的话被当成「太短」丢掉
                self.rec_start = time.time()
                log("麦克风已恢复，继续录音")
            else:
                log("麦克风恢复失败，建议检查系统默认录音设备")
        finally:
            self.audio_watchdog_busy = False

    def start_audio_watchdog(self):
        """常驻看门狗：录音期间每 0.5 秒查一次音频回调是否还在送数据。"""
        def loop():
            while not self.shutting_down:
                try:
                    self.audio_watchdog()
                except Exception as e:
                    log("音频看门狗出错：%s" % e)
                time.sleep(0.5)

        threading.Thread(target=loop, daemon=True).start()

    def play_cue(self, which):
        if not self.cfg.get("sound_enabled", True):
            return
        path = find_audio("press" if which == "press" else "release")
        if path:
            play_sound(path)

    def begin_record(self):
        if self.recording:
            return
        if self.loading or self.busy or not self.enabled:
            # 这三条以前全是静默 return，用户完全不知道热键为什么不响应
            log("热键已按下，但当前不能录音（loading=%s busy=%s enabled=%s）"
                % (self.loading, self.busy, self.enabled))
            return

        # 先把音频流修好，再清空缓冲：反过来的话，
        # 重开流时塞进来的残留音频会和这次录音混在一起
        alive = self.audio_stream_alive()
        if not alive:
            self.ensure_audio_stream()

        self.frames = []
        self.audio_frame_count = 0
        self.rec_start = time.time()
        self.recording = True
        self.set_state("rec")
        self.play_cue("press")
        log("开始录音（音频流%s）" % ("正常" if alive else "已重开"))

        if self.cfg.get("output_mode", "whole") == "stream":
            self.begin_stream()

    # ---------------- 流式输出 ----------------
    def ensure_stream_recognizer(self):
        """流式模型按需加载，第一次切到流式时会花 2 秒左右。"""
        if self.stream_recognizer is not None:
            return True
        for p in (STREAM_ENCODER, STREAM_DECODER, STREAM_TOKENS):
            if not os.path.isfile(p):
                log("流式模型缺失：%s" % p)
                self.cfg["output_mode"] = "whole"
                save_config(self.cfg)
                self.ui_call(lambda: messagebox.showwarning(
                    APP_NAME,
                    "流式模型没有找到，已自动切回「整段打印」。\n\n缺少：\n%s" % p,
                ))
                return False
        try:
            self.stream_loading = True
            t0 = time.time()
            self.stream_recognizer = sherpa_onnx.OnlineRecognizer.from_paraformer(
                tokens=STREAM_TOKENS, encoder=STREAM_ENCODER, decoder=STREAM_DECODER,
                num_threads=int(self.cfg.get("threads", 2) if str(self.cfg.get("threads", "auto")).isdigit() else self.threads_used or 2),
                sample_rate=SAMPLE_RATE, feature_dim=80,
                enable_endpoint_detection=False,
                decoding_method="greedy_search",
                provider="cpu", debug=False,
            )
            self.stream_loading = False
            log("流式模型加载完成，耗时 %.2f 秒" % (time.time() - t0))
            return True
        except Exception as e:
            self.stream_loading = False
            log("流式模型加载失败：%s\n%s" % (e, traceback.format_exc()))
            # 加载失败必须回退，否则之后每次录音都会静默丢弃
            self.cfg["output_mode"] = "whole"
            save_config(self.cfg)
            self.ui_call(lambda: messagebox.showwarning(
                APP_NAME,
                "流式模型加载失败，已自动切回「整段打印」。\n\n%s" % e,
            ))
            return False

    def begin_stream(self):
        """先建队列立刻开始收音频，模型放到后台加载 —— 免得开场那几秒的话被丢掉。"""
        try:
            self.stream_sent = ""
            self.stream_last = ""
            self.stream_obj = None
            self.stream_queue = queue.Queue()
            self.stream_stop = False
            # 流式期间会反复覆盖剪贴板，先存一份，结束后还原
            if self.cfg.get("restore_clipboard", True):
                try:
                    self.saved_clipboard = pyperclip.paste()
                except Exception:
                    self.saved_clipboard = None
                if self.saved_clipboard:
                    pyperclip.copy("")
            threading.Thread(target=self.stream_loop, daemon=True).start()
            log("流式录音开始")
        except Exception as e:
            log("启动流式失败：%s" % e)
            self.stream_queue = None

    def stream_loop(self):
        if not self.ensure_stream_recognizer():
            with self.stream_lock:
                self.stream_queue = None
            return
        with self.stream_lock:
            if self.stream_obj is None:
                self.stream_obj = self.stream_recognizer.create_stream()
        interval = max(150, int(self.cfg.get("stream_interval_ms", 600))) / 1000.0
        while not self.stream_stop:
            time.sleep(interval)
            if self.stream_stop:
                break
            self.stream_pump()

    def stream_pump(self):
        try:
            with self.stream_lock:
                q, obj = self.stream_queue, self.stream_obj
                if q is None or obj is None:
                    return
                while True:
                    try:
                        chunk = q.get_nowait()
                    except queue.Empty:
                        break
                    obj.accept_waveform(SAMPLE_RATE, chunk)
                while self.stream_recognizer.is_ready(obj):
                    self.stream_recognizer.decode_stream(obj)
                txt = self.stream_recognizer.get_result(obj) or ""
            if txt and txt != self.stream_last:
                self.stream_last = txt
                self.emit_stream_delta(txt)
        except Exception as e:
            log("流式解码出错：%s" % e)

    def emit_stream_delta(self, new_text):
        """
        流式结果只能追加，不能回退。
        模型改口（新结果不是旧结果的前缀延长）时直接跳过本次，避免把已上屏的字搞乱。
        """
        if not new_text.startswith(self.stream_sent):
            log("流式结果回退，跳过：%s" % new_text)
            return
        delta = new_text[len(self.stream_sent):]
        if not delta:
            return
        self.stream_sent = new_text

        # 热词只能作用于这一段增量，长词被切到两个片段里就会失效
        if self.cfg.get("hotword_enabled", True):
            try:
                fuzzy, exact = load_hotwords()
                delta = apply_hotwords(delta, fuzzy, exact,
                                       float(self.cfg.get("hotword_threshold", 0.84)))
            except Exception as e:
                log("流式热词出错：%s" % e)

        self.paste_delta(delta)
        log("流式上屏：%s" % delta)

    def paste_delta(self, text):
        if not text:
            return
        if not has_text_caret():
            log("流式：焦点已不在输入框，跳过：%s" % text)
            return
        try:
            pyperclip.copy(text)
            time.sleep(0.01)
            self.ctrl.press(keyboard.Key.ctrl)
            self.ctrl.press("v")
            self.ctrl.release("v")
            self.ctrl.release(keyboard.Key.ctrl)
        except Exception as e:
            log("流式粘贴失败：%s" % e)

    def finish_stream(self):
        self.stream_stop = True
        time.sleep(0.02)
        try:
            with self.stream_lock:
                q, obj = self.stream_queue, self.stream_obj
                # 模型刚加载完、pump 还没来得及建流时，这里补一个
                if obj is None and self.stream_recognizer is not None:
                    obj = self.stream_recognizer.create_stream()
                    self.stream_obj = obj
                if obj is None:
                    log("流式结束：识别器还没就绪，本段放弃")
                    return
                if q is not None:
                    while True:
                        try:
                            obj.accept_waveform(SAMPLE_RATE, q.get_nowait())
                        except queue.Empty:
                            break
                obj.input_finished()
                while self.stream_recognizer.is_ready(obj):
                    self.stream_recognizer.decode_stream(obj)
                txt = self.stream_recognizer.get_result(obj) or ""
            if txt:
                self.emit_stream_delta(txt)
            log("流式结束，共上屏 %d 字" % len(self.stream_sent))
        except Exception as e:
            log("结束流式出错：%s" % e)
        finally:
            if self.saved_clipboard is not None:
                try:
                    pyperclip.copy(self.saved_clipboard)
                except Exception:
                    pass
                self.saved_clipboard = None
            with self.stream_lock:
                self.stream_obj = None
                self.stream_queue = None
            self.busy = False
            self.set_state("idle")

    def end_record(self):
        if not self.recording:
            return
        self.recording = False
        self.play_cue("release")

        duration = time.time() - (self.rec_start or time.time())

        if self.cfg.get("output_mode", "whole") == "stream":
            self.finish_stream()
            return

        if not self.frames:
            # 这条以前是最要命的静默出口：热键正常响应、托盘正常变红，
            # 但录音回调一个字节都没送进来，日志却什么都不写
            log("录音结束，但没收到任何音频（录音时长 %.2f 秒，音频流%s，"
                "设备状态：%s）。已尝试重开麦克风，请再按一次热键重试。"
                % (duration,
                   "仍在线" if self.audio_stream_alive() else "已失效",
                   self.audio_status or "无告警"))
            self.set_state("idle")
            self.ensure_audio_stream()
            return

        audio = np.concatenate(self.frames, axis=0).flatten()
        self.frames = []
        real_duration = len(audio) / SAMPLE_RATE
        if real_duration < float(self.cfg.get("min_audio_sec", 0.35)):
            log("录音太短（%.2f 秒，按热键 %.2f 秒，仅收到 %d 帧音频），忽略"
                % (real_duration, duration, self.audio_frame_count))
            self.set_state("idle")
            return

        peak = float(np.max(np.abs(audio))) if audio.size else 0.0
        if peak < 0.006:
            log("音量过低（峰值 %.4f，需要在 %.2f 秒内达到 0.006），忽略"
                % (peak, real_duration))
            self.set_state("idle")
            return

        self.busy = True
        self.set_state("think")
        self.task_queue.put(audio)

    # ---------------- 识别 ----------------
    def start_worker(self):
        def loop():
            while True:
                audio = self.task_queue.get()
                if audio is None:
                    break
                try:
                    self.handle_audio(audio)
                except Exception as e:
                    log("识别出错：%s\n%s" % (e, traceback.format_exc()))
                    self.set_state("idle")
                finally:
                    self.busy = False
                    self.task_queue.task_done()

        self.worker = threading.Thread(target=loop, daemon=True)
        self.worker.start()

    def handle_audio(self, audio):
        if self.recognizer is None:
            self.set_state("idle")
            return
        t0 = time.time()
        stream = self.recognizer.create_stream()
        stream.accept_waveform(SAMPLE_RATE, audio)
        self.recognizer.decode_stream(stream)
        raw = (stream.result.text or "").strip()
        log("识别 %.2f 秒音频，用时 %.2f 秒：%s"
            % (len(audio) / SAMPLE_RATE, time.time() - t0, raw))

        if not raw:
            self.set_state("idle")
            return

        text = raw
        if self.cfg.get("hotword_enabled", True):
            fuzzy, exact = load_hotwords()
            text = apply_hotwords(raw, fuzzy, exact,
                                  float(self.cfg.get("hotword_threshold", 0.84)))

        if not has_text_caret():
            log("当前焦点不是输入位置，丢弃：%s" % text)
            self.set_state("idle")
            return

        self.last_text = text
        self.inject(text)
        self.set_state("idle")

    # ---------------- 上屏 ----------------
    def inject(self, text):
        old = None
        try:
            if self.cfg.get("restore_clipboard", True):
                try:
                    old = pyperclip.paste()
                except Exception:
                    old = None
            pyperclip.copy(text)
            time.sleep(0.03)
            self.ctrl.press(keyboard.Key.ctrl)
            self.ctrl.press("v")
            self.ctrl.release("v")
            self.ctrl.release(keyboard.Key.ctrl)
            time.sleep(int(self.cfg.get("paste_delay_ms", 150)) / 1000.0)
            if old is not None:
                try:
                    pyperclip.copy(old)
                except Exception:
                    pass
        except Exception as e:
            log("粘贴失败：%s" % e)

    # ---------------- 热键 ----------------
    def resolve_key(self, name):
        name = (name or "f9").strip().lower()
        if name in KEY_MAP:
            return KEY_MAP[name]
        if len(name) == 1:
            return keyboard.KeyCode.from_char(name)
        return keyboard.Key.f9

    def start_hotkey(self):
        target = self.resolve_key(self.cfg.get("hotkey", "f9"))

        def norm(k):
            if isinstance(k, keyboard.KeyCode):
                return k.char.lower() if k.char else None
            return k

        stop_key = norm(target)

        def on_press(key):
            if norm(key) != stop_key:
                return
            # 按住不放时系统会持续重复 press，用 key_down 挡住，只认第一次
            if self.key_down:
                return
            self.key_down = True

            if not self.enabled or self.loading:
                return
            if self.cfg.get("trigger_mode", "hold") == "hold":
                if not self.recording:
                    self.begin_record()
            else:
                # 点击模式：按下就立刻开始，不用等松开
                if self.recording:
                    self.end_record()
                else:
                    self.begin_record()

        def on_release(key):
            if norm(key) != stop_key:
                return
            self.key_down = False
            if self.cfg.get("trigger_mode", "hold") == "hold":
                if self.recording:
                    self.end_record()

        try:
            if self.hotkey_listener:
                self.hotkey_listener.stop()
        except Exception:
            pass
        self.hotkey_listener = keyboard.Listener(on_press=on_press, on_release=on_release)
        self.hotkey_listener.daemon = True
        self.hotkey_listener.start()
        log("热键已注册：%s，模式：%s"
            % (self.cfg.get("hotkey"), self.cfg.get("trigger_mode")))

    # ---------------- 托盘 ----------------
    def default_tray_image(self, state):
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        colors = {
            "idle": (44, 168, 92), "rec": (229, 72, 77), "think": (240, 170, 40),
            "error": (140, 140, 140), "loading": (150, 155, 165), "bench": (150, 155, 165),
        }
        d.ellipse((3, 3, 61, 61), fill=colors.get(state, colors["idle"]))
        d.rounded_rectangle((26, 16, 38, 40), radius=6, fill=(255, 255, 255, 240))
        d.arc((18, 26, 46, 50), start=200, end=340, fill=(255, 255, 255, 240), width=3)
        d.line((32, 47, 32, 53), fill=(255, 255, 255, 240), width=3)
        d.line((24, 54, 40, 54), fill=(255, 255, 255, 240), width=3)
        return img

    def tray_image(self):
        base = None
        try:
            if os.path.isfile(ICON_FILE):
                base = Image.open(ICON_FILE).convert("RGBA").resize((64, 64), Image.LANCZOS)
        except Exception:
            base = None
        if base is None:
            return self.default_tray_image(self.state)

        img = base.copy()
        d = ImageDraw.Draw(img)
        dot = {"idle": (44, 200, 100), "rec": (235, 70, 70), "think": (245, 180, 50),
               "error": (150, 150, 150), "loading": (170, 175, 185), "bench": (170, 175, 185)}
        d.ellipse((44, 44, 62, 62), fill=dot.get(self.state, dot["idle"]),
                  outline=(255, 255, 255, 255), width=2)
        return img

    def start_tray(self):
        def on_settings(icon=None, item=None):
            self.ui_call(self.open_window)

        def on_toggle(icon=None, item=None):
            self.ui_call(self.toggle_enabled)

        def on_quit(icon=None, item=None):
            self.ui_call(self.quit_app)

        menu = pystray.Menu(
            pystray.MenuItem("打开设置", on_settings, default=True),
            pystray.MenuItem("暂停 / 启用", on_toggle, checked=lambda item: self.enabled),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("退出", on_quit),
        )
        self.tray_icon = pystray.Icon(APP_NAME, self.tray_image(), APP_NAME, menu)
        threading.Thread(target=self.tray_icon.run, daemon=True).start()

    def set_state(self, state):
        self.state = state
        labels = {
            "loading": "正在加载模型…", "bench": "正在校准线程…", "idle": "待机",
            "rec": "正在录音…", "think": "识别中…", "error": "出错了",
        }
        try:
            if self.tray_icon:
                self.tray_icon.icon = self.tray_image()
                self.tray_icon.title = "%s · %s" % (APP_NAME, labels.get(state, state))
        except Exception:
            pass
        # 注意：这里要取 .root，SettingsWindow 本身没有 winfo_exists
        try:
            if self.window is not None and self.window.root.winfo_exists():
                self.window.set_status(labels.get(state, state))
        except Exception:
            pass

    def refresh_tray_icon(self):
        try:
            if self.tray_icon:
                self.tray_icon.icon = self.tray_image()
        except Exception:
            pass

    # ---------------- 界面调度 ----------------
    def ui_call(self, fn):
        try:
            self.root.after(0, fn)
        except Exception:
            pass

    def toggle_enabled(self):
        self.enabled = not self.enabled
        log("启用状态：%s" % self.enabled)
        try:
            if self.window is not None and self.window.root.winfo_exists():
                self.window.refresh()
        except Exception:
            pass

    def open_window(self):
        # 用新窗口替换旧窗口，彻底避免 withdraw 之后 deiconify 失效的问题
        if self.window is not None:
            try:
                if self.window.root.winfo_exists():
                    self.window.root.deiconify()
                    self.window.root.lift()
                    self.window.root.focus_force()
                    self.window.refresh()
                    return
            except Exception:
                pass
            self.window = None
        try:
            self.window = SettingsWindow(self)
        except Exception as e:
            # 构造失败时必须兜住，否则异常被 Tk 吞掉，用户看到的是点托盘毫无反应
            self.window = None
            log("打开设置窗口失败：%s\n%s" % (e, traceback.format_exc()))
            try:
                messagebox.showerror(APP_NAME, "设置窗口打不开：\n\n%s" % e)
            except Exception:
                pass

    def on_window_close(self):
        if self.cfg.get("close_action", "tray") == "exit":
            self.quit_app()
            return
        if self.window is not None:
            try:
                self.window.root.withdraw()
            except Exception:
                pass

    def quit_app(self):
        log("程序退出")
        self.shutting_down = True
        for closer in (
            lambda: self.close_audio_stream(),
            lambda: self.hotkey_listener.stop(),
            lambda: self.tray_icon.stop(),
        ):
            try:
                closer()
            except Exception:
                pass
        try:
            self.root.quit()
            self.root.destroy()
        except Exception:
            pass
        os._exit(0)

    def run(self):
        self.root.after(300, self.open_window)
        self.root.mainloop()


# ============================================================
# 设置窗口（现代扁平风格）
# ============================================================
class SettingsWindow:
    def __init__(self, app):
        self.app = app
        self.cfg = app.cfg
        self.root = tk.Toplevel(app.root)
        self.root.title(APP_TITLE)
        self.root.configure(bg=C_BG)
        self.root.resizable(False, True)
        self.root.protocol("WM_DELETE_WINDOW", app.on_window_close)
        try:
            if os.path.isfile(ICON_FILE):
                self.root.iconbitmap(ICON_FILE)
        except Exception:
            pass
        self._build()
        self.root.update_idletasks()
        w = 448
        # 上限不写死，跟着屏幕走；内容再多也能靠竖直拉伸看到底部按钮
        h = max(520, min(self.root.winfo_reqheight(), self.root.winfo_screenheight() - 120))
        self._center(w, h)
        self.refresh()

    def _center(self, w, h):
        self.root.update_idletasks()
        need = self.root.winfo_reqheight()
        log("窗口尺寸 %dx%d（内容需要高度 %d）" % (w, h, need))
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        self.root.geometry("%dx%d+%d+%d" % (w, h, (sw - w) // 2, max(60, (sh - h) // 3)))

    # ---- 基础控件 ----
    def _card(self, parent, title=None):
        outer = tk.Frame(parent, bg=C_BG)
        outer.pack(fill="x", padx=14, pady=(0, 10))
        if title:
            tk.Label(outer, text=title, bg=C_BG, fg=C_MUTED,
                     font=FONT_S, anchor="w").pack(anchor="w", padx=2, pady=(0, 4))
        card = tk.Frame(outer, bg=C_CARD, highlightbackground=C_BORDER,
                        highlightthickness=1)
        card.pack(fill="x")
        inner = tk.Frame(card, bg=C_CARD)
        inner.pack(fill="x", padx=12, pady=9)
        return inner

    def _row(self, parent, label, pady=(0, 0)):
        row = tk.Frame(parent, bg=C_CARD)
        row.pack(fill="x", pady=pady)
        tk.Label(row, text=label, bg=C_CARD, fg=C_TEXT, font=FONT,
                 width=8, anchor="w").pack(side="left")
        return row

    def _radio(self, parent, text, var, value):
        return tk.Radiobutton(
            parent, text=text, variable=var, value=value,
            bg=C_CARD, fg=C_TEXT, activebackground=C_CARD,
            selectcolor=C_CARD, font=FONT, anchor="w",
            highlightthickness=0, bd=0, cursor="hand2",
        )

    def _check(self, parent, text, var):
        return tk.Checkbutton(
            parent, text=text, variable=var,
            bg=C_CARD, fg=C_TEXT, activebackground=C_CARD,
            selectcolor=C_CARD, font=FONT, anchor="w",
            highlightthickness=0, bd=0, cursor="hand2",
        )

    def _btn(self, parent, text, cmd, primary=False, width=0):
        style = dict(
            text=text, command=cmd, font=FONT,
            relief="flat", bd=0, cursor="hand2",
            padx=14, pady=6,
        )
        if primary:
            style.update(bg=C_PRIMARY, fg="#ffffff", activebackground="#0e4bd6",
                         activeforeground="#ffffff")
        else:
            style.update(bg="#f2f3f5", fg=C_TEXT, activebackground=C_HOVER,
                         activeforeground=C_TEXT)
        if width:
            style["width"] = width
        return tk.Button(parent, **style)

    # ---- 布局 ----
    def _build(self):
        cfg = self.cfg

        head = tk.Frame(self.root, bg=C_BG)
        head.pack(fill="x", padx=18, pady=(14, 6))
        tk.Label(head, text="语音输入", bg=C_BG, fg=C_TEXT,
                 font=("Microsoft YaHei UI", 13, "bold")).pack(side="left")
        self.status_var = tk.StringVar(value="正在加载模型…")
        tk.Label(head, textvariable=self.status_var, bg=C_BG, fg=C_PRIMARY,
                 font=FONT).pack(side="right", pady=(6, 0))

        # 触发方式
        c1 = self._card(self.root, "触发方式")
        self.mode_var = tk.StringVar(value=cfg.get("trigger_mode", "hold"))
        r1 = tk.Frame(c1, bg=C_CARD)
        r1.pack(fill="x")
        self._radio(r1, "按住说话（按住期间录音，松开上屏）", self.mode_var, "hold").pack(anchor="w", pady=(0, 3))
        self._radio(r1, "点击说话（按一下开始，再按一下结束）", self.mode_var, "toggle").pack(anchor="w")

        r2 = tk.Frame(c1, bg=C_CARD)
        r2.pack(fill="x", pady=(8, 0))
        tk.Label(r2, text="快捷键", bg=C_CARD, fg=C_TEXT, font=FONT,
                 width=8, anchor="w").pack(side="left")
        self.hotkey_var = tk.StringVar(value=cfg.get("hotkey", "f9"))
        tk.Entry(r2, textvariable=self.hotkey_var, width=14, font=("Consolas", 9),
                 relief="flat", bg="#f2f3f5", fg=C_TEXT,
                 highlightthickness=1, highlightbackground=C_BORDER,
                 highlightcolor=C_PRIMARY, insertbackground=C_TEXT,
                 ).pack(side="left", ipady=3, padx=(0, 8))
        tk.Label(r2, text="f4~f12 / right_shift / caps_lock", bg=C_CARD,
                 fg=C_MUTED, font=FONT_S).pack(side="left")

        # 识别
        c2 = self._card(self.root, "识别")
        r3 = tk.Frame(c2, bg=C_CARD)
        r3.pack(fill="x")
        tk.Label(r3, text="CPU 线程", bg=C_CARD, fg=C_TEXT, font=FONT,
                 width=8, anchor="w").pack(side="left")
        threads = cfg.get("threads", "auto")
        self.thread_var = tk.StringVar(value="自动" if str(threads) == "auto" else str(threads))
        max_t = os.cpu_count() or 4
        self.thread_box = ttk.Combobox(
            r3, textvariable=self.thread_var, width=8, state="readonly", font=FONT,
            values=["自动"] + [str(i) for i in range(1, max_t + 1)],
        )
        self.thread_box.pack(side="left", padx=(0, 8))
        self._btn(r3, "开始调优", self.run_tune).pack(side="left")
        bench = (cfg.get("_bench") or {}).get("detail", "")
        self.tune_label = tk.Label(
            c2, text=("上次结果：%s" % bench) if bench else "自动：先用估值启动，后台会补测",
            bg=C_CARD, fg=C_MUTED, font=FONT_S, anchor="w", justify="left",
        )
        self.tune_label.pack(fill="x", pady=(6, 0))

        r4 = tk.Frame(c2, bg=C_CARD)
        r4.pack(fill="x", pady=(6, 0))
        tk.Label(r4, text="语言", bg=C_CARD, fg=C_TEXT, font=FONT,
                 width=8, anchor="w").pack(side="left")
        self.lang_var = tk.StringVar(value=cfg.get("language", "auto"))
        self._radio(r4, "中英自动", self.lang_var, "auto").pack(side="left", padx=(0, 12))
        self._radio(r4, "纯中文", self.lang_var, "zh").pack(side="left")

        # 上屏方式
        c25 = self._card(self.root, "上屏方式")
        self.output_var = tk.StringVar(value=cfg.get("output_mode", "whole"))
        self._radio(c25, "整段打印（说完一次性出字，准确率最高）",
                    self.output_var, "whole").pack(anchor="w", pady=(0, 3))
        self._radio(c25, "流式输出（边说边出字；热词可能匹配错误）",
                    self.output_var, "stream").pack(anchor="w")

        adv = tk.Frame(c25, bg=C_CARD)
        adv.pack(fill="x", pady=(7, 0), padx=(22, 0))
        tk.Label(adv, text="高级：每", bg=C_CARD, fg=C_MUTED, font=FONT_S).pack(side="left")
        self.interval_var = tk.StringVar(value=str(cfg.get("stream_interval_ms", 600)))
        tk.Entry(adv, textvariable=self.interval_var, width=5, font=FONT_S,
                 relief="flat", bg="#f2f3f5", fg=C_TEXT, justify="center",
                 highlightthickness=1, highlightbackground=C_BORDER,
                 highlightcolor=C_PRIMARY, insertbackground=C_TEXT,
                 ).pack(side="left", padx=4, ipady=2)
        tk.Label(adv, text="毫秒识别一次（越小越流畅，越吃 CPU）", bg=C_CARD,
                 fg=C_MUTED, font=FONT_S).pack(side="left")

        # 行为
        c3 = self._card(self.root, "行为")
        self.close_var = tk.StringVar(value=cfg.get("close_action", "tray"))
        self._radio(c3, "关闭窗口时缩到托盘，继续待命", self.close_var, "tray").pack(anchor="w", pady=(0, 3))
        self._radio(c3, "关闭窗口时直接退出程序", self.close_var, "exit").pack(anchor="w")
        r5 = tk.Frame(c3, bg=C_CARD)
        r5.pack(fill="x", pady=(8, 0))
        self.sound_var = tk.BooleanVar(value=cfg.get("sound_enabled", True))
        self._check(r5, "启用提示音", self.sound_var).pack(side="left", padx=(0, 16))
        self.hotword_var = tk.BooleanVar(value=cfg.get("hotword_enabled", True))
        self._check(r5, "启用热词替换", self.hotword_var).pack(side="left")

        # 资源
        c4 = self._card(self.root, "资源")
        r6 = tk.Frame(c4, bg=C_CARD)
        r6.pack(fill="x")
        self._btn(r6, "音频替换", self.replace_audio).pack(side="left", padx=(0, 8))
        self._btn(r6, "图标替换", self.replace_icon).pack(side="left", padx=(0, 8))
        self._btn(r6, "编辑热词", self.open_hotword).pack(side="left", padx=(0, 8))
        self._btn(r6, "恢复默认", self.restore_defaults).pack(side="left")

        # 底部
        bottom = tk.Frame(self.root, bg=C_BG)
        bottom.pack(fill="x", side="bottom", padx=14, pady=(4, 12))
        self._btn(bottom, "保存并应用", self.save, primary=True).pack(side="right")
        self._btn(bottom, "隐藏到托盘", self.hide).pack(side="right", padx=(0, 8))
        self._btn(bottom, "退出程序", self.app.quit_app).pack(side="left")

    # ---- 状态 ----
    def set_status(self, text):
        try:
            self.status_var.set(text)
        except Exception:
            pass

    def refresh(self):
        self.set_status({
            "loading": "正在加载模型…", "bench": "正在校准线程…", "idle": "待机",
            "rec": "正在录音…", "think": "识别中…", "error": "出错了",
        }.get(self.app.state, self.app.state))

    # ---- 资源替换 ----
    def replace_audio(self):
        start = filedialog.askopenfilename(
            title="选择「按下时」播放的音频",
            filetypes=[("音频文件", "*.wav *.mp3"), ("所有文件", "*.*")],
            parent=self.root,
        )
        if not start:
            return
        stop = filedialog.askopenfilename(
            title="选择「松开时」播放的音频",
            filetypes=[("音频文件", "*.wav *.mp3"), ("所有文件", "*.*")],
            parent=self.root,
        )
        if not stop:
            return
        try:
            import shutil
            ext_s = os.path.splitext(start)[1].lower()
            ext_e = os.path.splitext(stop)[1].lower()
            if ext_s not in (".wav", ".mp3") or ext_e not in (".wav", ".mp3"):
                messagebox.showwarning(APP_NAME, "只支持 wav 和 mp3。", parent=self.root)
                return
            # 先复制到临时文件，再删旧的，最后改名。
            # 这样即使源文件就是当前在用的那个（会被删），也不会丢。
            for src, base in ((start, "press"), (stop, "release")):
                ext = os.path.splitext(src)[1].lower()
                tmp = os.path.join(AUDIO_DIR, "_tmp_%s%s" % (base, ext))
                shutil.copy2(src, tmp)
                for old in (".wav", ".mp3"):
                    p = os.path.join(AUDIO_DIR, base + old)
                    if os.path.isfile(p):
                        os.remove(p)
                os.replace(tmp, os.path.join(AUDIO_DIR, base + ext))
            self.app.play_cue("press")
            messagebox.showinfo(APP_NAME, "提示音已替换。", parent=self.root)
        except Exception as e:
            log("替换音频失败：%s" % e)
            messagebox.showerror(APP_NAME, "替换失败：\n%s" % e, parent=self.root)

    def replace_icon(self):
        path = filedialog.askopenfilename(
            title="选择托盘图标（.ico）",
            filetypes=[("图标文件", "*.ico"), ("所有文件", "*.*")],
            parent=self.root,
        )
        if not path:
            return
        if not path.lower().endswith(".ico"):
            messagebox.showwarning(APP_NAME, "请选择 .ico 格式的图标文件。", parent=self.root)
            return
        try:
            import shutil
            Image.open(path).verify()
            shutil.copy2(path, ICON_FILE)
            self.app.refresh_tray_icon()
            try:
                self.root.iconbitmap(ICON_FILE)
            except Exception:
                pass
            messagebox.showinfo(APP_NAME, "图标已替换，托盘已经更新。", parent=self.root)
        except Exception as e:
            log("替换图标失败：%s" % e)
            messagebox.showerror(APP_NAME, "这个 ico 好像打不开：\n%s" % e, parent=self.root)

    def restore_defaults(self):
        if not messagebox.askyesno(
            APP_NAME,
            "会把提示音和图标恢复成内置的默认版本。\n热词表和你的其他设置不受影响。\n\n继续吗？",
            parent=self.root,
        ):
            return
        try:
            for base in ("press", "release"):
                for ext in (".wav", ".mp3"):
                    p = os.path.join(AUDIO_DIR, base + ext)
                    if os.path.isfile(p):
                        os.remove(p)
            if os.path.isfile(ICON_FILE):
                os.remove(ICON_FILE)
            make_default_sounds()
            make_default_icon()
            self.app.refresh_tray_icon()
            messagebox.showinfo(APP_NAME, "已恢复内置的提示音和图标。", parent=self.root)
        except Exception as e:
            log("恢复默认失败：%s" % e)
            messagebox.showerror(APP_NAME, "恢复失败：\n%s" % e, parent=self.root)

    def open_hotword(self):
        try:
            os.startfile(HOTWORD_FILE)
        except Exception as e:
            messagebox.showerror(APP_NAME, "打不开热词文件：\n%s" % e, parent=self.root)

    # ---- 调优 ----
    def run_tune(self):
        if self.app.recognizer is None:
            messagebox.showinfo(APP_NAME, "模型还在加载，等几秒再试。", parent=self.root)
            return
        cands = thread_candidates()
        if not messagebox.askyesno(
            APP_NAME,
            "会依次测试这些线程数：%s\n\n大概需要 %d 秒，期间不能说话。继续吗？"
            % ("、".join(str(c) for c in cands), len(cands) * 4),
            parent=self.root,
        ):
            return
        self.tune_label.config(text="正在测试，请不要操作…")

        def progress(idx, total, t):
            def ui():
                self.tune_label.config(text="正在测试 %d 线程（%d/%d）…" % (t, idx + 1, total))
            self.app.ui_call(ui)

        def work():
            try:
                scores = benchmark_threads(cands, progress=progress)
                best = pick_threads(scores)
                detail = "  ".join("%d线程 %.3fs" % (k, v) for k, v in sorted(scores.items()))

                def done():
                    self.tune_label.config(text="推荐 %d 线程：%s" % (best, detail))
                    self.thread_var.set(str(best))
                    self.app.cfg["_bench"] = {
                        "cpu": cpu_fingerprint(),
                        "cores": os.cpu_count() or 0,
                        "chosen": best,
                        "detail": detail,
                    }
                    save_config(self.app.cfg)
                    messagebox.showinfo(
                        APP_NAME,
                        "测试完成，推荐使用 %d 线程。\n\n%s\n\n下拉框已经设成 %d，"
                        "你想换别的档位也可以，点「保存并应用」后重启程序生效。"
                        % (best, detail, best),
                        parent=self.root,
                    )
                self.app.ui_call(done)
            except Exception as e:
                log("调优失败：%s\n%s" % (e, traceback.format_exc()))
                self.app.ui_call(lambda: self.tune_label.config(text="调优失败，看运行日志"))
        threading.Thread(target=work, daemon=True).start()

    # ---- 保存 ----
    def save(self):
        cfg = self.cfg
        cfg["hotkey"] = (self.hotkey_var.get() or "f9").strip().lower()
        cfg["trigger_mode"] = self.mode_var.get()
        cfg["output_mode"] = self.output_var.get()
        try:
            cfg["stream_interval_ms"] = max(150, min(int(self.interval_var.get()), 5000))
        except Exception:
            cfg["stream_interval_ms"] = 600
        tv = self.thread_var.get()
        cfg["threads"] = "auto" if tv == "自动" else int(tv)
        cfg["language"] = self.lang_var.get()
        cfg["close_action"] = self.close_var.get()
        cfg["sound_enabled"] = bool(self.sound_var.get())
        cfg["hotword_enabled"] = bool(self.hotword_var.get())
        save_config(cfg)
        self.app.start_hotkey()

        # 切到流式就后台预加载，免得第一次录音干等两秒
        if cfg["output_mode"] == "stream" and self.app.stream_recognizer is None:
            threading.Thread(target=self.app.ensure_stream_recognizer, daemon=True).start()

        need_restart = (self.app.threads_used and
                        str(cfg["threads"]) != "auto" and
                        int(cfg["threads"]) != self.app.threads_used)
        if need_restart:
            messagebox.showinfo(
                APP_NAME,
                "设置已保存。\n\n线程数改动需要重启程序生效，其他项目已经立即生效。",
                parent=self.root,
            )
        else:
            messagebox.showinfo(APP_NAME, "设置已保存，立即生效。", parent=self.root)

    def hide(self):
        try:
            self.root.withdraw()
        except Exception:
            pass


# ============================================================
def hide_console():
    try:
        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 0)
    except Exception:
        pass


def set_dpi_aware():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def main():
    hide_console()
    set_dpi_aware()

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    _mutex = kernel32.CreateMutexW(None, False, "VoiceInputToolMutex_4F2A")
    if ctypes.get_last_error() == 183:
        try:
            messagebox.showinfo(APP_NAME, "程序已经在运行了，看屏幕右下角托盘。")
        except Exception:
            pass
        sys.exit(0)

    try:
        app = VoiceInputApp()
        app.run()
    except Exception as e:
        log("启动失败：%s\n%s" % (e, traceback.format_exc()))
        try:
            messagebox.showerror(APP_NAME, "启动失败：\n\n%s" % e)
        except Exception:
            pass


if __name__ == "__main__":
    main()
