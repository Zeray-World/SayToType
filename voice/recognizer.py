#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
识别器工厂 —— 把 25 个模型 / 20+ 种架构统一到一套接口。

语音输入原来只写死了两种：
    OfflineRecognizer.from_sense_voice(...)
    OnlineRecognizer.from_paraformer(...)
本模块按模型清单里的 arch 字段分派到 sherpa_onnx 对应的工厂方法，
新增模型只要在 models.json 里写对 arch 和 files 的 title，不用改代码。

设计约定（很重要，改之前先读）：
  * 文件靠 `title` 定位，不靠硬编码文件名。title 取值见 ARCH_SPECS 的 slot 列表。
  * 任何参数缺失都抛 ModelError，带清楚的中文原因，绝不让程序带着半截配置跑。
  * 只用 sherpa_onnx 真实存在的工厂；清单里出现不认识的 arch 直接报错。
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Callable


class ModelError(Exception):
    """模型无法创建识别器时抛出，message 是给人看的中文原因。"""


# ══════════════════════════════════════════════════════════════════
#  架构规格表
# ══════════════════════════════════════════════════════════════════
# factory: sherpa_onnx 上的工厂方法名
# kind:    offline | online
# slots:   需要哪些文件（对应模型清单里 files[].title）
# required_kwargs: 除文件外必须传的参数（如 funasr_nano 的 tokenizer）
ARCH_SPECS = {
    # ---------- 整段（offline） ----------
    "sense_voice": {
        "kind": "offline", "factory": "from_sense_voice",
        "slots": ["模型主体", "词表"],
        "label": "SenseVoice",
    },
    "paraformer": {
        "kind": "offline", "factory": "from_paraformer",
        "slots": ["模型主体", "词表"],
        "label": "Paraformer",
    },
    "zipformer_ctc": {
        "kind": "offline", "factory": "from_zipformer_ctc",
        "slots": ["模型主体", "词表"],
        "label": "Zipformer CTC",
    },
    "nemo_ctc": {
        "kind": "offline", "factory": "from_nemo_ctc",
        "slots": ["模型主体", "词表"],
        "label": "NeMo CTC",
    },
    "nemo_transducer": {
        "kind": "offline", "factory": "from_transducer",
        "slots": ["encoder", "decoder", "joiner", "词表"],
        "label": "NeMo Transducer",
    },
    "whisper": {
        "kind": "offline", "factory": "from_whisper",
        "slots": ["encoder", "decoder", "词表"],
        "label": "Whisper",
    },
    "moonshine": {
        "kind": "offline", "factory": "from_moonshine",
        "slots": ["preprocess", "encoder", "decoder(uncached)",
                  "decoder(cached)", "词表"],
        "label": "Moonshine",
    },
    "moonshine_v2": {
        "kind": "offline", "factory": "from_moonshine_v2",
        "slots": ["encoder", "decoder(uncached)", "decoder(cached)", "词表"],
        "label": "Moonshine v2",
    },
    "fire_red_asr": {
        "kind": "offline", "factory": "from_fire_red_asr",
        "slots": ["encoder", "decoder", "词表"],
        "label": "FireRedASR",
    },
    "telespeech_ctc": {
        "kind": "offline", "factory": "from_telespeech_ctc",
        "slots": ["模型主体", "词表"],
        "label": "TeleSpeech CTC",
    },
    "dolphin_ctc": {
        "kind": "offline", "factory": "from_dolphin_ctc",
        "slots": ["模型主体", "词表"],
        "label": "Dolphin",
    },
    "omnilingual_asr_ctc": {
        "kind": "offline", "factory": "from_omnilingual_asr_ctc",
        "slots": ["模型主体", "词表"],
        "label": "Omnilingual ASR",
    },
    "wenet_ctc": {
        "kind": "offline", "factory": "from_wenet_ctc",
        "slots": ["模型主体", "词表"],
        "label": "WeNet CTC",
    },
    "tdnn_ctc": {
        "kind": "offline", "factory": "from_tdnn_ctc",
        "slots": ["模型主体", "词表"],
        "label": "TDNN CTC",
    },
    "qwen3_asr": {
        "kind": "offline", "factory": "from_qwen3_asr",
        "slots": ["模型主体", "词表"],
        "label": "Qwen3 ASR",
    },
    "funasr_nano": {
        "kind": "offline", "factory": "from_funasr_nano",
        "slots": ["embedding", "encoder_adaptor", "llm", "tokenizer"],
        "label": "FunASR Nano",
    },

    # ---------- 流式（online） ----------
    "paraformer_online": {
        "kind": "online", "factory": "from_paraformer",
        "slots": ["encoder", "decoder", "词表"],
        "label": "Paraformer（流式）",
    },
    "transducer_online": {
        "kind": "online", "factory": "from_transducer",
        "slots": ["encoder", "decoder", "joiner", "词表"],
        "label": "Transducer（流式）",
    },
    "zipformer2_ctc_online": {
        "kind": "online", "factory": "from_zipformer2_ctc",
        "slots": ["模型主体", "词表"],
        "label": "Zipformer2 CTC（流式）",
    },
    "nemo_ctc_online": {
        "kind": "online", "factory": "from_nemo_ctc",
        "slots": ["模型主体", "词表"],
        "label": "NeMo CTC（流式）",
    },
    "wenet_ctc_online": {
        "kind": "online", "factory": "from_wenet_ctc",
        "slots": ["模型主体", "词表"],
        "label": "WeNet CTC（流式）",
    },
}


# ══════════════════════════════════════════════════════════════════
#  工具
# ══════════════════════════════════════════════════════════════════

def arch_spec(arch: str) -> dict:
    spec = ARCH_SPECS.get(arch)
    if not spec:
        raise ModelError(
            "未知的模型架构「%s」。当前支持：%s"
            % (arch, "、".join(sorted(ARCH_SPECS))))
    return spec


def is_online(arch: str) -> bool:
    return arch_spec(arch)["kind"] == "online"


def model_dir_for(models_root: Path, model: dict) -> Path:
    """
    从模型清单推导该模型在磁盘上的目录。
    取第一个文件的 path 的父目录——清单里同一模型的文件都在同一目录下。
    """
    files = model.get("files") or []
    if not files:
        raise ModelError("模型 %s 没有任何文件" % model.get("id"))
    rel = Path(files[0]["path"]).parent
    return Path(models_root) / rel


def resolve_files(models_root: Path, model: dict) -> dict:
    """
    把清单里的 title 映射到真实绝对路径，并检查文件在不在、大小对不对。
    返回 {title: 路径}。缺文件时抛 ModelError，把缺哪些写清楚。
    """
    root = Path(models_root)
    out = {}
    missing = []
    wrong_size = []
    for f in model.get("files") or []:
        title = f.get("title") or Path(f["path"]).name
        p = root / f["path"]
        if not p.is_file():
            missing.append(f["path"])
            continue
        expect = f.get("size")
        if expect and p.stat().st_size != int(expect):
            wrong_size.append("%s（%d/%d 字节）"
                              % (f["path"], p.stat().st_size, int(expect)))
            continue
        out[title] = str(p)
    if missing:
        raise ModelError("模型「%s」缺少文件：\n  %s\n请先在「主页 → 模型管理」里下载。"
                         % (model.get("name"), "\n  ".join(missing)))
    if wrong_size:
        raise ModelError("模型「%s」文件不完整：\n  %s\n建议重新下载。"
                         % (model.get("name"), "\n  ".join(wrong_size)))
    return out


def check_ready(models_root: Path, model: dict) -> tuple:
    """
    不抛异常地检查模型是否可用。返回 (是否可用, 原因)。
    给 GUI 的列表和「开始识别」前置判断用。
    """
    try:
        spec = arch_spec(model.get("arch", ""))
    except ModelError as e:
        return False, str(e)
    try:
        files = resolve_files(models_root, model)
    except ModelError as e:
        return False, str(e)
    lack = [s for s in spec["slots"] if s not in files]
    if lack:
        return False, "缺少这些组成部分：%s" % "、".join(lack)
    return True, ""


# ══════════════════════════════════════════════════════════════════
#  创建识别器
# ══════════════════════════════════════════════════════════════════

def _kwargs_for(arch: str, files: dict, num_threads: int,
                language: str = "", extra: dict | None = None) -> dict:
    """
    按架构把「title→路径」翻译成 sherpa_onnx 工厂函数的参数名。
    这里集中处理各架构参数名不一致的问题（比如 Paraformer 叫 paraformer，
    SenseVoice 叫 model，Whisper 拆 encoder/decoder）。
    """
    extra = extra or {}
    f = files

    def need(slot):
        p = f.get(slot)
        if not p:
            raise ModelError("缺少组成部分「%s」" % slot)
        return p

    base = {"num_threads": num_threads}

    if arch == "sense_voice":
        base.update(model=need("模型主体"), tokens=need("词表"))
        # language 传空字符串 = 自动判断；传具体语言可略微提速提准
        base["language"] = language if language and language != "auto" else ""
        base["use_itn"] = True
    elif arch == "paraformer":
        base.update(paraformer=need("模型主体"), tokens=need("词表"))
    elif arch in ("zipformer_ctc", "nemo_ctc", "dolphin_ctc",
                  "omnilingual_asr_ctc", "wenet_ctc", "tdnn_ctc",
                  "telespeech_ctc"):
        base.update(model=need("模型主体"), tokens=need("词表"))
        if arch == "telespeech_ctc":
            base["feature_dim"] = 40     # 这个模型的 FBank 维度是 40 不是 80
    elif arch in ("nemo_transducer",):
        base.update(encoder=need("encoder"), decoder=need("decoder"),
                    joiner=need("joiner"), tokens=need("词表"))
    elif arch == "whisper":
        base.update(encoder=need("encoder"), decoder=need("decoder"),
                    tokens=need("词表"))
        # Whisper 必须显式给语言；auto 时用空串让它自己判（较慢但可用）
        lang = language if language and language != "auto" else "en"
        base["language"] = lang
        base["task"] = "transcribe"
    elif arch == "moonshine":
        base.update(preprocessor=need("preprocess"), encoder=need("encoder"),
                    uncached_decoder=need("decoder(uncached)"),
                    cached_decoder=need("decoder(cached)"),
                    tokens=need("词表"))
    elif arch == "moonshine_v2":
        base.update(encoder=need("encoder"),
                    uncached_decoder=need("decoder(uncached)"),
                    cached_decoder=need("decoder(cached)"),
                    tokens=need("词表"))
    elif arch == "fire_red_asr":
        base.update(encoder=need("encoder"), decoder=need("decoder"),
                    tokens=need("词表"))
    elif arch == "funasr_nano":
        base.update(encoder_adaptor=need("encoder_adaptor"), llm=need("llm"),
                    embedding=need("embedding"), tokenizer=need("tokenizer"))
    elif arch == "paraformer_online":
        base.update(tokens=need("词表"), encoder=need("encoder"),
                    decoder=need("decoder"))
        base.pop("num_threads", None)
        base["num_threads"] = num_threads
    elif arch == "transducer_online":
        base.update(tokens=need("词表"), encoder=need("encoder"),
                    decoder=need("decoder"), joiner=need("joiner"))
    elif arch in ("zipformer2_ctc_online", "nemo_ctc_online"):
        base.update(tokens=need("词表"), model=need("模型主体"))
    elif arch == "wenet_ctc_online":
        base.update(tokens=need("词表"), model=need("模型主体"))
    else:
        raise ModelError("架构「%s」还没有实现参数映射" % arch)

    base.update(extra)
    return base


def create_offline(models_root: Path, model: dict, num_threads: int = 2,
                   language: str = "auto", extra: dict | None = None):
    """
    创建整段识别器。
    model 是 models.json 里的一条；只有 kind=offline 的架构能用。
    """
    import sherpa_onnx
    arch = model.get("arch", "")
    spec = arch_spec(arch)
    if spec["kind"] != "offline":
        raise ModelError("「%s」是流式模型，不能用于整段识别" % model.get("name"))
    files = resolve_files(models_root, model)
    kwargs = _kwargs_for(arch, files, num_threads, language, extra)
    factory = getattr(sherpa_onnx.OfflineRecognizer, spec["factory"], None)
    if factory is None:
        raise ModelError(
            "当前 sherpa-onnx 版本没有 OfflineRecognizer.%s，"
            "请升级：pip install -U sherpa-onnx" % spec["factory"])
    try:
        return factory(**kwargs)
    except TypeError as e:
        raise ModelError("创建识别器参数不匹配（%s）：%s" % (arch, e))
    except Exception as e:
        raise ModelError("创建识别器失败（%s）：%s" % (arch, e))


def create_online(models_root: Path, model: dict, num_threads: int = 2,
                  language: str = "auto", extra: dict | None = None,
                  enable_endpoint: bool = True):
    """创建流式识别器。只有 kind=online 的架构能用。"""
    import sherpa_onnx
    arch = model.get("arch", "")
    spec = arch_spec(arch)
    if spec["kind"] != "online":
        raise ModelError("「%s」是整段模型，不能用于流式识别" % model.get("name"))
    files = resolve_files(models_root, model)
    kwargs = _kwargs_for(arch, files, num_threads, language, extra)
    kwargs["enable_endpoint_detection"] = bool(enable_endpoint)
    factory = getattr(sherpa_onnx.OnlineRecognizer, spec["factory"], None)
    if factory is None:
        raise ModelError(
            "当前 sherpa-onnx 版本没有 OnlineRecognizer.%s，"
            "请升级：pip install -U sherpa-onnx" % spec["factory"])
    try:
        return factory(**kwargs)
    except TypeError as e:
        raise ModelError("创建流式识别器参数不匹配（%s）：%s" % (arch, e))
    except Exception as e:
        raise ModelError("创建流式识别器失败（%s）：%s" % (arch, e))


def recognize_file(models_root: Path, model: dict, wav_path: str,
                   num_threads: int = 2, language: str = "auto") -> str:
    """
    对单个 wav 文件整段识别，返回文本。
    只用于自检和「试一下这个模型」，不给主流程用。
    """
    import wave
    import numpy as np
    with wave.open(str(wav_path), "rb") as w:
        frames = w.readframes(w.getnframes())
        sr = w.getframerate()
        nch = w.getnchannels()
        sw = w.getsampwidth()
    if sw != 2:
        raise ModelError("只支持 16-bit PCM wav，当前是 %d 字节采样" % sw)
    audio = np.frombuffer(frames, dtype=np.int16).astype("float32") / 32768.0
    if nch > 1:
        audio = audio.reshape(-1, nch).mean(axis=1)
    rec = create_offline(models_root, model, num_threads, language)
    st = rec.create_stream()
    st.accept_waveform(sr, audio)
    rec.decode_stream(st)
    return st.result.text
