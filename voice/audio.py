#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
提示音 / 图标生成 —— 从原 语音输入.py 抽出。
全部用代码生成，不依赖外部素材文件，换机器也不会缺资源。
"""

from __future__ import annotations

import struct
import wave
from pathlib import Path

from . import config as C


def write_wav(path: Path, samples, sr=44100):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(b"".join(struct.pack("<h", int(max(-32767, min(32767, s * 32767))))
                               for s in samples))


def make_default_sounds():
    """
    内置默认提示音：代码现场合成，不依赖外部文件。
    参数与原版一致（双音、15% 淡入淡出）：
        按下 = 880Hz 45ms + 1320Hz 45ms
        松开 = 990Hz 40ms + 660Hz 70ms
    只要用户已经放了同名音频（自己换过的），就绝不覆盖。
    """
    if find_audio("press") and find_audio("release"):
        return
    import math
    sr = 44100

    def tone(freq, ms, vol=0.35):
        n = int(sr * ms / 1000)
        fade = max(1, int(n * 0.15))
        out = []
        for i in range(n):
            v = math.sin(2 * math.pi * freq * i / sr)
            if i < fade:
                v *= i / fade
            if i >= n - fade:
                v *= (n - i) / fade
            out.append(v * vol)
        return out

    try:
        if not find_audio("press"):
            write_wav(C.PRESS_SOUND, tone(880, 45) + tone(1320, 45), sr)
        if not find_audio("release"):
            write_wav(C.RELEASE_SOUND, tone(990, 40) + tone(660, 70), sr)
    except Exception:
        pass


def find_audio(base: str):
    """按 press/release 找实际存在的提示音文件（.wav 或 .mp3）。"""
    for ext in (".wav", ".mp3"):
        p = C.AUDIO_DIR / ("%s%s" % (base, ext))
        if p.is_file():
            return p
    return None


def make_default_icon():
    """生成一个简单的麦克风图标。已有就不覆盖。"""
    if C.ICON_FILE.is_file():
        return
    try:
        from PIL import Image, ImageDraw
        size = 256
        img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        # 圆角底
        d.rounded_rectangle([8, 8, size - 8, size - 8], radius=56,
                            fill=(22, 93, 255, 255))
        # 麦克风主体
        cx = size // 2
        d.rounded_rectangle([cx - 34, 52, cx + 34, 148], radius=34,
                            fill=(255, 255, 255, 255))
        # 支架弧
        d.arc([cx - 62, 92, cx + 62, 196], start=0, end=180,
              fill=(255, 255, 255, 255), width=14)
        # 立柱
        d.rounded_rectangle([cx - 8, 186, cx + 8, 220], radius=8,
                            fill=(255, 255, 255, 255))
        C.ICON_FILE.parent.mkdir(parents=True, exist_ok=True)
        img.save(str(C.ICON_FILE), format="ICO",
                 sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (256, 256)])
    except Exception:
        pass


def play_sound(which: str, cfg: dict):
    if not cfg.get("sound_enabled", True):
        return
    path = C.PRESS_SOUND if which == "press" else C.RELEASE_SOUND
    if not path.is_file():
        return
    try:
        import sys
        if sys.platform == "win32":
            import winsound
            winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC)
        else:
            import subprocess
            for cmd in (["afplay", str(path)], ["aplay", "-q", str(path)]):
                try:
                    subprocess.Popen(cmd, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL)
                    return
                except Exception:
                    continue
    except Exception:
        pass


# ══════════════════════════════════════════════════════
#  提示音替换 / 恢复（原程序行为）
# ══════════════════════════════════════════════════════
AUDIO_SUFFIXES = (".wav", ".mp3")


def current_audio_path(which: str):
    """返回当前实际在用的提示音文件（.wav 或 .mp3），没有就 None。"""
    for ext in AUDIO_SUFFIXES:
        p = C.AUDIO_DIR / ("%s%s" % (which, ext))
        if p.is_file():
            return p
    return None


def replace_sound(which: str, src: str) -> str:
    """
    用 src 替换 press/release 提示音。
    先复制到临时文件、删旧文件、再改名 —— 这样即使 src 就是当前正在用的
    那个文件（会被删掉）也不会丢。
    返回新的目标路径。
    """
    import shutil
    src_p = Path(src)
    if not src_p.is_file():
        raise IOError("源文件不存在：%s" % src)
    ext = src_p.suffix.lower()
    if ext not in AUDIO_SUFFIXES:
        raise ValueError("只支持 wav 和 mp3，当前是 %s" % ext)

    C.AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    tmp = C.AUDIO_DIR / ("_tmp_%s%s" % (which, ext))
    shutil.copy2(str(src_p), str(tmp))
    for old in AUDIO_SUFFIXES:
        p = C.AUDIO_DIR / ("%s%s" % (which, old))
        if p.is_file():
            try:
                p.unlink()
            except Exception:
                pass
    dest = C.AUDIO_DIR / ("%s%s" % (which, ext))
    tmp.replace(dest)
    return str(dest)


def replace_icon(src: str) -> str:
    """替换托盘图标，替换前先验证这个 ico 能不能打开。"""
    import shutil
    src_p = Path(src)
    if not src_p.is_file():
        raise IOError("源文件不存在：%s" % src)
    if src_p.suffix.lower() != ".ico":
        raise ValueError("请选择 .ico 格式的图标文件")
    from PIL import Image
    Image.open(str(src_p)).verify()      # 打不开就直接抛，不写坏文件
    C.ICON_FILE.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(str(src_p), str(C.ICON_FILE))
    return str(C.ICON_FILE)


def restore_defaults() -> None:
    """把提示音和图标恢复成内置版本。"""
    for base in ("press", "release"):
        for ext in AUDIO_SUFFIXES:
            p = C.AUDIO_DIR / ("%s%s" % (base, ext))
            if p.is_file():
                try:
                    p.unlink()
                except Exception:
                    pass
    if C.ICON_FILE.is_file():
        try:
            C.ICON_FILE.unlink()
        except Exception:
            pass
    make_default_sounds()
    make_default_icon()
