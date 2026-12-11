#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
统一启动入口。

用法：
    python main.py            # 启动 GUI（双分页：主页 / 语音输入）
    python main.py --check    # 只做环境自检，不开窗口
    python main.py --list     # 命令行列出全部模型与状态

这个文件替换了原来的「下载模型.bat」，也接管了「语音输入.py」的启动职责。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def force_utf8():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def cmd_check() -> int:
    from voice import catalog, config as C, recognizer as R

    fails = []
    print("== 环境自检 ==")
    print("  Python %s" % sys.version.split()[0])

    # 依赖
    for mod in ("numpy", "sounddevice", "sherpa_onnx", "pynput",
                "pyperclip", "PIL", "pypinyin"):
        try:
            __import__(mod)
            print("  [OK]   %s" % mod)
        except Exception as e:
            print("  [缺失] %s（%s）" % (mod, e))
            fails.append("依赖缺失：%s" % mod)

    # 清单
    try:
        data = catalog.load_catalog()
        print("  [OK]   模型清单：%d 个模型" % len(data["models"]))
    except Exception as e:
        print("  [错误] %s" % e)
        return 2

    # 架构映射
    bad = []
    for m in data["models"]:
        try:
            spec = R.arch_spec(m["arch"])
            lack = [s for s in spec["slots"]
                    if s not in [f.get("title") for f in m["files"]]]
            if lack:
                bad.append("%s 缺 %s" % (m["id"], lack))
        except R.ModelError as e:
            bad.append(str(e))
    if bad:
        print("  [错误] %d 个模型的架构映射有问题：" % len(bad))
        for b in bad:
            print("         %s" % b)
        fails.append("架构映射")
    else:
        print("  [OK]   25 个模型架构映射全部正常")

    # 模型目录
    root = Path(C.load_config().get("models_root") or C.MODELS_DIR)
    print("  模型目录：%s" % root)
    items = catalog.annotate(root, data)
    ready = [m for m in items if m["state"] == "ready"]
    print("  已就绪 %d / %d" % (len(ready), len(items)))

    print()
    if fails:
        print("有问题 %d 项" % len(fails))
        return 1
    print("自检通过")
    return 0


def cmd_list() -> int:
    from voice import catalog, config as C
    from voice.widgets import human_size

    data = catalog.load_catalog()
    root = Path(C.load_config().get("models_root") or C.MODELS_DIR)
    items = catalog.annotate(root, data)
    print("模型目录：%s" % root)
    print("-" * 88)
    for cat in catalog.categories(data):
        print("\n【%s】%s" % (cat["name"], cat.get("desc", "")))
        sub = [m for m in items if m.get("category") == cat["id"]]
        for m in catalog.sort_models(sub, "default"):
            mark = {"ready": "✓", "partial": "~", "missing": "·",
                    "downloading": "↓"}[m["state"]]
            print("  %s %-30s %-9s q=%-3d s=%-3d b=%-3d %8s  %s"
                  % (mark, m["name"], human_size(m["size_mb"] * 1048576),
                     m["_quality"], m["_speed"], m["_balanced"],
                     catalog.lang_label(m.get("langs"))[:16], m["arch"]))
    return 0


def main(argv=None) -> int:
    force_utf8()
    ap = argparse.ArgumentParser(prog="main", description="语音输入工具 v2")
    ap.add_argument("--check", action="store_true", help="环境自检")
    ap.add_argument("--list", action="store_true", help="列出全部模型")
    args = ap.parse_args(argv)

    if args.check:
        return cmd_check()
    if args.list:
        return cmd_list()

    from voice.main_window import main as run_gui
    run_gui()
    return 0


if __name__ == "__main__":
    sys.exit(main())
