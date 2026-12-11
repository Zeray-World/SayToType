#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模型目录 —— 读清单、判状态、排序。

排序规则（按你的要求）：
    默认排序（default）：已下载的排在最前，各自组内按名称 A→Z。
                         只有这个模式会显示「已下载」标签。
    质量最好（quality）：按 quality 分降序（最强→最弱）
    速度最快（speed）  ：按 speed 分降序（最快→最慢）
    最平衡（balanced） ：按 balanced 分降序

三档分数来自 models.json 的 scores 字段，分数有出处（见 evidence 字段）。
"""

from __future__ import annotations

import json
from pathlib import Path

SORT_MODES = [
    ("default", "默认排序", "已下载优先，A→Z"),
    ("quality", "质量最好", "识别准确率从高到低"),
    ("speed", "速度最快", "识别速度从快到慢"),
    ("balanced", "最平衡", "精度与速度的综合分从高到低"),
]

CATALOG_FILE = Path(__file__).resolve().parent.parent / "模型管理器" / "数据" / "models.json"


class CatalogError(Exception):
    pass


def load_catalog(path: Path | None = None) -> dict:
    p = Path(path) if path else CATALOG_FILE
    if not p.is_file():
        raise CatalogError("找不到模型清单：%s" % p)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise CatalogError("模型清单不是合法 JSON：%s（%s）" % (p.name, e))
    models = data.get("models")
    if not isinstance(models, list) or not models:
        raise CatalogError("模型清单里没有 models")
    for m in models:
        for k in ("id", "name", "files", "arch"):
            if k not in m:
                raise CatalogError("模型条目缺少 %s：%r" % (k, m.get("id")))
    return data


def categories(data: dict) -> list:
    cats = data.get("categories") or []
    if cats:
        return cats
    seen = []
    for m in data.get("models", []):
        c = m.get("category", "offline")
        if c not in seen:
            seen.append(c)
    return [{"id": c, "name": c, "desc": ""} for c in seen]


def model_state(models_root: Path, model: dict) -> dict:
    """返回 {state, bytes_on_disk, bytes_expected, present, total_files}。"""
    root = Path(models_root)
    present = 0
    on_disk = 0
    expect = 0
    has_part = False
    for f in model.get("files") or []:
        p = root / f["path"]
        sz = int(f.get("size") or 0)
        expect += sz
        if p.is_file():
            real = p.stat().st_size
            on_disk += real
            if sz and real == sz:
                present += 1
        if (p.parent / (p.name + ".part")).is_file():
            has_part = True
    total = len(model.get("files") or [])
    if has_part and present < total:
        state = "downloading"
    elif present == total and total > 0:
        state = "ready"
    elif present == 0 and on_disk == 0:
        state = "missing"
    else:
        state = "partial"
    return {"state": state, "present": present, "total_files": total,
            "bytes_on_disk": on_disk, "bytes_expected": expect}


def annotate(models_root: Path, data: dict) -> list:
    """给每个模型挂上状态，返回新列表（不改原数据）。"""
    out = []
    for m in data.get("models", []):
        item = dict(m)
        st = model_state(models_root, m)
        item.update({"state": st["state"],
                     "bytes_on_disk": st["bytes_on_disk"],
                     "bytes_expected": st["bytes_expected"],
                     "present": st["present"],
                     "total_files": st["total_files"]})
        scores = m.get("scores") or {}
        item["_quality"] = float(scores.get("quality", m.get("quality", 0)) or 0)
        item["_speed"] = float(scores.get("speed", m.get("speed", 0)) or 0)
        item["_balanced"] = float(scores.get("balanced", 0) or 0)
        out.append(item)
    return out


def sort_models(items: list, mode: str = "default") -> list:
    """
    按模式排序。
    默认：已下载在前（ready/partial/downloading 都算「有」），组内 A→Z；
    其余三种：分数降序，分数相同再按名称 A→Z。
    """
    if mode == "quality":
        return sorted(items, key=lambda m: (-m["_quality"], m["name"].lower()))
    if mode == "speed":
        return sorted(items, key=lambda m: (-m["_speed"], m["name"].lower()))
    if mode == "balanced":
        return sorted(items, key=lambda m: (-m["_balanced"], m["name"].lower()))
    # default
    def key(m):
        downloaded = 0 if m["state"] in ("ready", "partial", "downloading") else 1
        return (downloaded, m["name"].lower())
    return sorted(items, key=key)


def show_downloaded_badge(mode: str) -> bool:
    """只有默认排序显示「已下载」标签。"""
    return mode == "default"


def by_id(data: dict, model_id: str) -> dict | None:
    for m in data.get("models", []):
        if m["id"] == model_id:
            return m
    return None


def pick_default(data: dict, kind: str) -> dict | None:
    """按整段/流式挑一个默认模型：优先 required 且 default，其次该类别第一个。"""
    want_online = (kind == "streaming")
    cands = [m for m in data.get("models", [])
             if (m.get("arch", "").endswith("_online") or
                 "online" in m.get("arch", "")) == want_online]
    if not cands:
        return None
    for m in cands:
        if m.get("default"):
            return m
    for m in cands:
        if m.get("required"):
            return m
    return cands[0]


def lang_label(langs) -> str:
    """把语言代码翻译成简短中文标签。"""
    table = {
        "zh": "中文", "en": "英文", "ja": "日文", "ko": "韩文", "yue": "粤语",
        "zh-sichuan": "川渝", "multilingual": "多语种",
        "multilingual-eu": "欧洲25语", "multilingual-asian": "亚洲40语",
        "1600-languages": "1600语种",
    }
    out = []
    for l in langs or []:
        out.append(table.get(l, l))
    return " · ".join(out)
