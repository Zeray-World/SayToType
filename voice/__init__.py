#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
voice —— 语音输入功能包。

模块划分：
    config     路径、配置读写、麦克风枚举、日志
    bench      线程数自动校准
    recognizer 25 个模型 / 20+ 架构的统一识别器工厂
    engine     录音 + 识别 + 上屏（不含界面）
    hotwords   热词替换
    inject     粘贴上屏
    audio      提示音与图标生成
    catalog    模型清单读取、状态、排序
"""

__version__ = "2.0.0"
