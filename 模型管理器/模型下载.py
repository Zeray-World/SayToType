#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模型下载 —— 「下载模型.bat」的 Python 重写版，同时充当 GUI 的内核库。

设计原则（全部满足「不准硬编码」）：
  * 不出现任何盘符、用户名、绝对路径。所有路径从 __file__ 推导或从配置读取。
  * 模型清单在 数据/models.json，源清单在 数据/sources.json —— 都是数据，不是代码。
  * 下载地址由 sources.json 的 template 拼装，代码里没有任何 URL 字面量。
  * 加速度是实测的，测速结果写进配置；随时可以 --test 重测。

命令行用法：
    python 模型下载.py list                # 列出模型与状态
    python 模型下载.py test                # 实测各源速度并保存
    python 模型下载.py download sensevoice # 下载指定模型
    python 模型下载.py download all        # 下载全部启用的模型
    python 模型下载.py verify              # 校验已下载文件完整性
    python 模型下载.py migrate --to PATH   # 把已下好的模型迁到新目录
    python 模型下载.py doctor              # 环境体检
    python 模型下载.py selftest            # 离线自检（不联网）

退出码：0 成功 / 1 部分失败 / 2 配置或数据错误 / 3 无事可做
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import socket
import ssl
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

APP_NAME = "模型管理器"
APP_VERSION = "1.0.0"

# ── 路径推导：全部相对本文件，换机器、换盘符、换用户名都不用改 ──────────────
TOOL_DIR = Path(__file__).resolve().parent
DATA_DIR = TOOL_DIR / "数据"
MODELS_JSON = DATA_DIR / "models.json"
SOURCES_JSON = DATA_DIR / "sources.json"
# 默认模型目录：与本工具同级的 models（即语音输入工具的 models），纯相对推导
DEFAULT_MODELS_DIR = TOOL_DIR.parent / "models"

UA = "model-manager/%s (+https://localhost)" % APP_VERSION
PART_SUFFIX = ".part"
MB = 1024 * 1024


# ══════════════════════════════════════════════════════════════════
#  配置
# ══════════════════════════════════════════════════════════════════

# 三档策略。这是「框架默认提供」的三档，不是硬编码的下载地址，
# 只影响并发数、分块、校验强度与源选择方式。
PROFILES = {
    "fastest": {
        "label": "最快",
        "desc": "全部源同时抢，谁先下完用谁；校验只查大小",
        "workers": 8,
        "chunk_mb": 4,
        "race_sources": True,
        "verify": "size",
        "retries": 4,
    },
    "balanced": {
        "label": "平衡",
        "desc": "按实测速度依次尝试源；大小对得上就算通过，默认档",
        "workers": 4,
        "chunk_mb": 2,
        "race_sources": False,
        "verify": "size",
        "retries": 5,
    },
    "quality": {
        "label": "质量",
        "desc": "慢速单流，强制校验 sha256，最稳最省流量",
        "workers": 1,
        "chunk_mb": 1,
        "race_sources": False,
        "verify": "sha256",
        "retries": 8,
    },
}
DEFAULT_PROFILE = "balanced"


def _config_candidates():
    """配置文件可能的位置，按优先级排列。全是推导出来的，没有写死路径。"""
    out = []
    # 1) 便携模式：工具目录下 配置/config.json
    out.append(TOOL_DIR / "配置" / "config.json")
    # 2) 用户级：LOCALAPPDATA（Linux/macOS 用 XDG / Library）
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CONFIG_HOME")
    if not base:
        home = os.environ.get("HOME") or os.environ.get("USERPROFILE")
        if home:
            base = str(Path(home) / (".config" if os.name != "nt" else "AppData/Local"))
    if base:
        out.append(Path(base) / APP_NAME / "config.json")
    return out


def config_path() -> Path:
    """挑第一个可写的位置；都不可写就退回工具目录。"""
    for p in _config_candidates():
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            probe = p.parent / ".write_test"
            probe.write_bytes(b"1")
            probe.unlink()
            return p
        except Exception:
            continue
    return _config_candidates()[0]


def default_config() -> dict:
    return {
        "schema": 1,
        "models_dir": str(DEFAULT_MODELS_DIR),
        "profile": DEFAULT_PROFILE,
        "source_mode": "auto",          # auto | builtin | 具体 source id
        "speed": {},                     # {source_id: {"bps": float, "ts": epoch}}
        "timeout": 25,
        "proxy": "",                     # 空 = 用系统/环境代理
        "max_retries": None,             # None = 用档位里的值
        "rate_limit_mb": 0,              # 0 = 不限速
        "verify_after_download": True,
        "enabled_sources": [],           # 空 = 用 sources.json 里的 enabled 字段
        "last_models_dir": "",           # 用于迁移时判断旧路径
    }


def load_config() -> dict:
    cfg = default_config()
    p = config_path()
    if p.is_file():
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                cfg.update(raw)
        except Exception as e:
            print("[配置] 读取失败，改用默认值：%s" % e, file=sys.stderr)
    return cfg


def save_config(cfg: dict) -> None:
    p = config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


# ══════════════════════════════════════════════════════════════════
#  清单加载
# ══════════════════════════════════════════════════════════════════

class DataError(Exception):
    pass


def _read_json(path: Path):
    if not path.is_file():
        raise DataError("找不到数据文件：%s" % path)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise DataError("数据文件不是合法 JSON：%s（%s）" % (path.name, e))


def load_models() -> list:
    data = _read_json(MODELS_JSON)
    models = data.get("models") or []
    if not isinstance(models, list) or not models:
        raise DataError("models.json 里没有 models 数组或为空")
    for m in models:
        for key in ("id", "name", "files"):
            if key not in m:
                raise DataError("models.json 条目缺少字段 %s：%r" % (key, m))
        if not isinstance(m["files"], list) or not m["files"]:
            raise DataError("模型 %s 没有 files" % m.get("id"))
        for f in m["files"]:
            for key in ("path", "repo", "remote"):
                if not f.get(key):
                    raise DataError("模型 %s 的文件缺少 %s" % (m["id"], key))
    return models


def load_sources() -> list:
    data = _read_json(SOURCES_JSON)
    sources = data.get("sources") or []
    if not isinstance(sources, list) or not sources:
        raise DataError("sources.json 里没有 sources 数组或为空")
    for s in sources:
        for key in ("id", "name", "template"):
            if not s.get(key):
                raise DataError("sources.json 条目缺少字段 %s：%r" % (key, s))
    return sources


def builtin_source_id() -> str:
    """
    返回「框架自带」源的 id。
    容错：sources.json 里声明的 builtin id 若已不在源列表里
    （用户删了它、或换了自定义 sources.json），依次退化为
    「标记 builtin=true 的那个」→「第一个源」，绝不返回一个不存在的 id。
    """
    declared = (_read_json(SOURCES_JSON).get("builtin") or "").strip()
    try:
        srcs = load_sources()
    except DataError:
        return declared or ""
    ids = [s["id"] for s in srcs]
    if declared and declared in ids:
        return declared
    for s in srcs:
        if s.get("builtin"):
            return s["id"]
    return ids[0] if ids else ""


def sources_data() -> dict:
    return _read_json(SOURCES_JSON)


def save_sources(data: dict) -> None:
    tmp = SOURCES_JSON.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(SOURCES_JSON)


def source_url(src: dict, f: dict) -> str:
    return src["template"].replace("{repo}", f["repo"]).replace("{remote}", f["remote"])


def active_sources(cfg: dict | None = None) -> list:
    """按配置过滤出启用的源。"""
    cfg = cfg or load_config()
    all_src = load_sources()
    want = cfg.get("enabled_sources") or []
    out = []
    for s in all_src:
        if want:
            if s["id"] in want:
                out.append(s)
        elif s.get("enabled", True):
            out.append(s)
    return out or [s for s in all_src if s.get("enabled", True)] or all_src


def ordered_sources(cfg: dict) -> list:
    """按 source_mode 与实测速度给出尝试顺序。"""
    srcs = active_sources(cfg)
    mode = cfg.get("source_mode", "auto")
    if mode == "builtin":
        bid = builtin_source_id()
        return sorted(srcs, key=lambda s: 0 if s["id"] == bid else 1)
    if mode and mode not in ("auto", ""):
        picked = [s for s in srcs if s["id"] == mode]
        if picked:
            return picked + [s for s in srcs if s["id"] != mode]
    speed = cfg.get("speed") or {}
    def key(s):
        v = speed.get(s["id"]) or {}
        return -(v.get("bps") or 0)
    return sorted(srcs, key=key)


def sorted_by_speed(cfg: dict) -> list:
    """纯粹按实测速度排序，忽略 source_mode。测速展示用这个，别让模式干扰结果。"""
    srcs = active_sources(cfg)
    speed = cfg.get("speed") or {}
    def key(s):
        v = speed.get(s["id"]) or {}
        return -(v.get("bps") or 0)
    return sorted(srcs, key=key)


def profile_of(cfg: dict) -> dict:
    p = PROFILES.get(cfg.get("profile") or DEFAULT_PROFILE) or PROFILES[DEFAULT_PROFILE]
    return dict(p)


# ══════════════════════════════════════════════════════════════════
#  网络
# ══════════════════════════════════════════════════════════════════

def build_opener(cfg: dict):
    handlers = []
    proxy = (cfg.get("proxy") or "").strip()
    if proxy:
        handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    # else 交给 urllib 默认（会自动读环境变量与系统代理）
    try:
        handlers.append(urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    except Exception:
        pass
    return urllib.request.build_opener(*handlers)


def open_url(opener, url: str, cfg: dict, extra_headers: dict | None = None, timeout=None):
    headers = {"User-Agent": UA, "Accept": "*/*"}
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(url, headers=headers)
    return opener.open(req, timeout=timeout or cfg.get("timeout", 25))


def _range_probe_bps(opener, url: str, nbytes: int, cfg: dict, timeout: float):
    """在 url 上取 nbytes 字节并计时，返回 (bps, 实际字节数)。"""
    t0 = time.time()
    got = 0
    with open_url(opener, url, cfg, {"Range": "bytes=0-%d" % max(0, nbytes - 1)},
                  timeout=timeout) as r:
        while got < nbytes:
            chunk = r.read(min(65536, nbytes - got))
            if not chunk:
                break
            got += len(chunk)
    dt = max(time.time() - t0, 1e-6)
    return got / dt, got


def test_sources(cfg: dict, progress=None, nbytes: int | None = None) -> dict:
    """
    实测每个启用源的速度。速度是量出来的，不是写死的。
    做法：挑清单里最大的那个文件，用 Range 拉一小段计时，换算成 B/s。
    """
    models = load_models()
    biggest = None
    for m in models:
        for f in m["files"]:
            if biggest is None or (f.get("size") or 0) > (biggest.get("size") or 0):
                biggest = f
    if biggest is None:
        raise DataError("清单里找不到可用于测速的文件")
    sd = sources_data()
    nbytes = int(nbytes or sd.get("probe_bytes") or 262144)
    timeout = float(sd.get("probe_timeout") or 10)
    opener = build_opener(cfg)
    result = {}
    srcs = active_sources(cfg)
    for i, s in enumerate(srcs):
        url = source_url(s, biggest)
        if progress:
            progress({"event": "probe_start", "source": s["id"], "name": s["name"],
                      "index": i, "total": len(srcs)})
        try:
            bps, got = _range_probe_bps(opener, url, nbytes, cfg, timeout)
            result[s["id"]] = {"bps": bps, "ts": time.time(), "ok": True,
                               "bytes": got, "error": ""}
        except Exception as e:
            result[s["id"]] = {"bps": 0.0, "ts": time.time(), "ok": False,
                               "bytes": 0, "error": _short_err(e)}
        if progress:
            progress({"event": "probe_done", "source": s["id"], "name": s["name"],
                      "result": result[s["id"]], "index": i, "total": len(srcs)})
    cfg["speed"] = result
    save_config(cfg)
    return result


def _short_err(e) -> str:
    if isinstance(e, urllib.error.HTTPError):
        return "HTTP %s %s" % (e.code, e.reason)
    if isinstance(e, urllib.error.URLError):
        return str(e.reason)
    if isinstance(e, socket.timeout):
        return "超时"
    return "%s: %s" % (type(e).__name__, e)


# ══════════════════════════════════════════════════════════════════
#  下载（支持断点续传）
# ══════════════════════════════════════════════════════════════════

class Cancelled(Exception):
    pass


def human_size(n) -> str:
    try:
        n = float(n)
    except (TypeError, ValueError):
        return "-"
    if n <= 0:
        return "0 B"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return ("%.0f %s" % (n, unit)) if unit == "B" else ("%.1f %s" % (n, unit))
        n /= 1024.0


def _download_once(opener, url, dest: Path, expect_size, cfg, profile,
                   cancel: threading.Event, progress, label: str,
                   stop_if: threading.Event | None = None) -> Path:
    """
    把 url 下到 dest（带 .part 续传）。返回 .part 路径。
    服务端支持 Range 就续传，不支持就从头下（并给出提示）。

    stop_if 用于竞速模式：另一个源已经下完时置位，
    本函数在下一个数据块处立刻停下，避免整份下完才发现白干。
    """
    part = dest.with_name(dest.name + PART_SUFFIX)
    dest.parent.mkdir(parents=True, exist_ok=True)
    have = part.stat().st_size if part.is_file() else 0
    if expect_size and have > expect_size:
        part.unlink()
        have = 0

    headers = {}
    if have:
        headers["Range"] = "bytes=%d-" % have
    try:
        r = open_url(opener, url, cfg, headers)
    except urllib.error.HTTPError as e:
        if e.code == 416 and have:
            # 已经下完了
            return part
        raise

    status = getattr(r, "status", 200)
    resumed = have > 0 and status == 206
    if have and not resumed:
        # 服务端不认 Range，只能重下
        if progress:
            progress({"event": "log", "level": "warn",
                      "message": "%s：该源不支持断点续传，从头开始" % label})
        have = 0
    mode = "ab" if resumed else "wb"

    total = None
    clen = r.headers.get("Content-Length")
    crange = r.headers.get("Content-Range")
    if crange and "/" in crange:
        try:
            total = int(crange.rsplit("/", 1)[1])
        except ValueError:
            total = None
    elif clen:
        try:
            total = int(clen) + have
        except ValueError:
            pass
    if total is None and expect_size:
        total = expect_size

    done = have
    t0 = time.time()
    last_report = 0.0
    rate_limit = float(cfg.get("rate_limit_mb") or 0) * MB  # B/s，0=不限
    chunk = max(64 * 1024, int(profile.get("chunk_mb", 2) * MB) // 2)

    with open(part, mode) as fh:
        while True:
            if cancel.is_set():
                raise Cancelled()
            if stop_if is not None and stop_if.is_set():
                raise Cancelled()
            chunk_data = r.read(chunk)
            if not chunk_data:
                break
            fh.write(chunk_data)
            done += len(chunk_data)
            if rate_limit > 0:
                expect_elapsed = done / rate_limit
                real_elapsed = time.time() - t0
                if expect_elapsed > real_elapsed:
                    time.sleep(expect_elapsed - real_elapsed)
            now = time.time()
            if progress and (now - last_report >= 0.15):
                last_report = now
                spd = done / max(now - t0, 1e-6)
                progress({"event": "progress", "label": label, "done": done,
                          "total": total, "bps": spd})
    if progress:
        spd = (done - have) / max(time.time() - t0, 1e-6)
        progress({"event": "progress", "label": label, "done": done,
                  "total": total, "bps": spd})
    return part


def sha256_of(path: Path, cancel: threading.Event | None = None, progress=None,
              label: str = "") -> str:
    h = hashlib.sha256()
    total = path.stat().st_size
    done = 0
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(MB), b""):
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            h.update(block)
            done += len(block)
            if progress and total > 0:
                progress({"event": "hash", "label": label, "done": done, "total": total})
    return h.hexdigest()


def _file_ok(path: Path, f: dict, strict_sha: bool, cancel=None) -> tuple:
    """返回 (是否完整, 原因)。"""
    if not path.is_file():
        return False, "缺失"
    size = path.stat().st_size
    expect = f.get("size")
    if expect and size != int(expect):
        return False, "大小不符（%d/%d）" % (size, int(expect))
    want_sha = (f.get("sha256") or "").strip().lower()
    if strict_sha and want_sha:
        try:
            got = sha256_of(path, cancel)
        except Cancelled:
            return False, "已取消"
        if got != want_sha:
            return False, "sha256 不符"
    return True, "完整"


def download_file(cfg: dict, f: dict, models_dir: Path, profile: dict,
                  cancel: threading.Event, progress, model_name: str,
                  strict_sha: bool) -> tuple:
    """
    下载单个文件。返回 (ok, message)。
    策略：
      * 档位 race_sources=True → 每个源各写自己的 .part，谁先成功用谁，其余取消
      * 否则按实测速度顺序依次尝试，失败自动切下一个源
      * 成功后再按校验强度决定是否算 sha256
    """
    dest = models_dir / f["path"]
    label = "%s / %s" % (model_name, f.get("title") or Path(f["path"]).name)
    expect = f.get("size")
    want_sha = (f.get("sha256") or "").strip().lower()

    # 已存在且完整 → 跳过
    if dest.is_file():
        ok, why = _file_ok(dest, f, strict_sha and bool(want_sha), cancel)
        if ok:
            if progress:
                progress({"event": "log", "level": "skip",
                          "message": "%s：已存在且完整，跳过" % label})
            return True, "已存在"
        if progress:
            progress({"event": "log", "level": "warn",
                      "message": "%s：已存在但%s，重新下载" % (label, why)})
        try:
            dest.unlink()
        except Exception:
            pass

    srcs = ordered_sources(cfg)
    retries = int(cfg.get("max_retries") or profile.get("retries", 4))
    opener = build_opener(cfg)
    errors = []

    def finish(part: Path) -> tuple:
        """校验 .part 并落到正式文件名。

        注意：这里只在档位明确要求（strict_sha）时才算 sha256。
        平衡/最快档按设计「大小对得上就算通过」，逐文件全量 sha
        会把这些档位拖慢到和质量档一样。需要更严时由 download_model
        在整体下载完成后统一补一次深度校验（verify_after_download）。
        """
        size = part.stat().st_size
        if expect and size != int(expect):
            return False, "下载不完整（%d/%d 字节）" % (size, int(expect))
        if strict_sha and want_sha:
            got = sha256_of(part, cancel, progress, label)
            if got != want_sha:
                return False, "sha256 校验失败"
        if dest.exists():
            dest.unlink()
        part.replace(dest)
        return True, "完成"

    if profile.get("race_sources") and len(srcs) > 1:
        stop = threading.Event()
        win = {}
        win_lock = threading.Lock()

        def worker(src):
            part = dest.with_name(dest.name + ".part." + src["id"])
            for attempt in range(retries):
                if stop.is_set() or cancel.is_set():
                    return
                try:
                    _download_once(opener, source_url(src, f), part, expect,
                                   cfg, profile, cancel, progress,
                                   "%s [%s]" % (label, src["name"]),
                                   stop_if=stop)
                    if part.is_file() and (not expect or
                                          part.stat().st_size == int(expect)):
                        with win_lock:
                            if not stop.is_set():
                                win["src"] = src
                                win["part"] = part
                                stop.set()
                        return
                except Cancelled:
                    # 被停止（别的源赢了）或用户取消，都直接退出，不重试
                    return
                except Exception as e:
                    errors.append("%s: %s" % (src["name"], _short_err(e)))
                    if stop.is_set() or cancel.is_set():
                        return
                    time.sleep(min(1.5 * (attempt + 1), 4))

        threads = [threading.Thread(target=worker, args=(s,), daemon=True)
                   for s in srcs]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        part = win.get("part")
        if part and part.is_file():
            try:
                ok, msg = finish(part)
            except Cancelled:
                ok, msg = False, "已取消"
            # 清理落败的 .part
            for s in srcs:
                p = dest.with_name(dest.name + ".part." + s["id"])
                if p != part and p.is_file():
                    try:
                        p.unlink()
                    except Exception:
                        pass
            if ok:
                if progress:
                    progress({"event": "log", "level": "ok",
                              "message": "%s：%s（源：%s）"
                                         % (label, msg, win["src"]["name"])})
                return True, msg
            errors.append(msg)
        return False, "；".join(errors[-3:]) or "全部源失败"

    # 顺序模式
    last_msg = ""
    for src in srcs:
        if cancel.is_set():
            return False, "已取消"
        url = source_url(src, f)
        for attempt in range(retries):
            if cancel.is_set():
                return False, "已取消"
            try:
                part = _download_once(opener, url, dest, expect, cfg, profile,
                                      cancel, progress,
                                      "%s [%s]" % (label, src["name"]))
                ok, msg = finish(part)
                if ok:
                    if progress:
                        progress({"event": "log", "level": "ok",
                                  "message": "%s：%s（源：%s）"
                                             % (label, msg, src["name"])})
                    return True, msg
                last_msg = msg
                if progress:
                    progress({"event": "log", "level": "warn",
                              "message": "%s：%s（源：%s），换源重试"
                                         % (label, msg, src["name"])})
                break
            except Cancelled:
                return False, "已取消"
            except Exception as e:
                last_msg = _short_err(e)
                if progress:
                    progress({"event": "log", "level": "warn",
                              "message": "%s：%s（源：%s），第 %d 次重试"
                                         % (label, last_msg, src["name"], attempt + 1)})
                time.sleep(min(1.2 * (attempt + 1), 5))
    return False, last_msg or "全部源失败"


def download_model(cfg: dict, model: dict, progress=None,
                   cancel: threading.Event | None = None) -> dict:
    """下载一个模型的全部文件。返回结果字典。"""
    cancel = cancel or threading.Event()
    profile = profile_of(cfg)
    models_dir = Path(cfg["models_dir"]).expanduser()
    strict_sha = profile.get("verify") == "sha256"
    if cfg.get("verify_after_download") and profile.get("verify") == "size":
        pass  # 大小校验已在 finish() 里做；勾了「下载后深度校验」时下面再补 sha
    results = {}
    all_ok = True
    for f in model["files"]:
        if progress:
            progress({"event": "file_start", "model": model["id"],
                      "file": f["path"], "title": f.get("title")})
        ok, msg = download_file(cfg, f, models_dir, profile, cancel, progress,
                                model["name"], strict_sha)
        results[f["path"]] = {"ok": ok, "message": msg}
        if not ok:
            all_ok = False
            break
        # 勾选了「下载后深度校验」但档位只查大小时，补一次 sha256
        if cfg.get("verify_after_download") and not strict_sha and f.get("sha256"):
            dest = models_dir / f["path"]
            if progress:
                progress({"event": "log", "level": "info",
                          "message": "%s：补做 sha256 校验…"
                                     % (f.get("title") or f["path"])})
            try:
                got = sha256_of(dest, cancel, progress, f["path"])
                if got != f["sha256"].lower():
                    results[f["path"]] = {"ok": False, "message": "sha256 不符"}
                    all_ok = False
                    break
            except Cancelled:
                results[f["path"]] = {"ok": False, "message": "已取消"}
                all_ok = False
                break
    if progress:
        progress({"event": "model_done", "model": model["id"], "ok": all_ok})
    return {"ok": all_ok, "files": results}


# ══════════════════════════════════════════════════════════════════
#  状态
# ══════════════════════════════════════════════════════════════════

def coincident_part_files(models_dir: Path, model: dict) -> list:
    """找出这个模型残留的 .part（含竞速用的 .part.<源>）。"""
    out = []
    for f in model["files"]:
        d = models_dir / f["path"]
        parent = d.parent
        if not parent.is_dir():
            continue
        for p in parent.glob(d.name + PART_SUFFIX + "*"):
            out.append(p)
    return out


def model_state(models_dir: Path, model: dict, cancel=None) -> dict:
    """
    一眼可见的状态：ready / partial / missing / downloading
    附带占用空间（只算清单里的文件，不误算别的）。
    """
    files = []
    present = 0
    total_bytes = 0
    expect_bytes = 0
    has_part = False
    for f in model["files"]:
        p = models_dir / f["path"]
        expect = int(f.get("size") or 0)
        expect_bytes += expect
        if p.is_file():
            sz = p.stat().st_size
            total_bytes += sz
            if expect and sz == expect:
                present += 1
                ok = True
            else:
                ok = False
        else:
            ok = False
        if (p.parent / (p.name + PART_SUFFIX)).is_file():
            has_part = True
        files.append({"path": f["path"], "title": f.get("title") or p.name,
                      "exists": p.is_file(), "ok": ok, "size": expect})
    if has_part and present < len(model["files"]):
        state = "downloading"
    elif present == len(model["files"]):
        state = "ready"
    elif present == 0 and total_bytes == 0:
        state = "missing"
    else:
        state = "partial"
    return {"state": state, "present": present, "total_files": len(model["files"]),
            "bytes_on_disk": total_bytes, "bytes_expected": expect_bytes,
            "files": files}


def all_states(models_dir: Path | None = None, cfg: dict | None = None) -> list:
    cfg = cfg or load_config()
    models_dir = Path(models_dir or cfg["models_dir"]).expanduser()
    out = []
    for m in load_models():
        st = model_state(models_dir, m)
        st["model"] = m
        out.append(st)
    return out


# ══════════════════════════════════════════════════════════════════
#  迁移：改路径后模型跟着走
# ══════════════════════════════════════════════════════════════════

def migrate_models(old_dir: Path, new_dir: Path, progress=None) -> dict:
    """
    把已下好的模型从 old_dir 迁到 new_dir。
    * 目标已存在同名完整文件 → 不覆盖，直接删源（避免两份对不上）
    * 目标不完整 → 用源覆盖
    * 跨盘用 copy2 + 校验大小后删源；同盘直接 move
    返回 {"moved": [...], "skipped": [...], "failed": [...]}
    """
    old_dir = Path(old_dir).expanduser()
    new_dir = Path(new_dir).expanduser()
    res = {"moved": [], "skipped": [], "failed": []}
    if old_dir.resolve() == new_dir.resolve():
        return res
    if not old_dir.is_dir():
        return res
    models = load_models()
    for m in models:
        for f in m["files"]:
            src = old_dir / f["path"]
            if not src.is_file():
                continue
            dst = new_dir / f["path"]
            expect = int(f.get("size") or 0)
            if dst.is_file() and expect and dst.stat().st_size == expect:
                res["skipped"].append(f["path"])
                continue
            try:
                dst.parent.mkdir(parents=True, exist_ok=True)
                if progress:
                    progress({"event": "migrate", "path": f["path"]})
                same_vol = False
                try:
                    same_vol = os.stat(src).st_dev == os.stat(dst.parent).st_dev
                except Exception:
                    same_vol = False
                if same_vol:
                    if dst.exists():
                        dst.unlink()
                    shutil.move(str(src), str(dst))
                else:
                    shutil.copy2(str(src), str(dst))
                    if expect and dst.stat().st_size != expect:
                        raise IOError("复制后大小不符")
                    src.unlink()
                res["moved"].append(f["path"])
            except Exception as e:
                res["failed"].append({"path": f["path"], "error": _short_err(e)})
    # 清掉迁移后空掉的目录
    for m in models:
        for f in m["files"]:
            d = (old_dir / f["path"]).parent
            while d.is_dir() and d != old_dir:
                try:
                    if any(d.iterdir()):
                        break
                    d.rmdir()
                except Exception:
                    break
                d = d.parent
    return res


def set_models_dir(cfg: dict, new_dir: str, do_migrate=True, progress=None) -> dict:
    """设置页改路径时调用：先迁移，再写配置。"""
    old = Path(cfg.get("models_dir") or DEFAULT_MODELS_DIR).expanduser()
    new = Path(new_dir).expanduser()
    new.mkdir(parents=True, exist_ok=True)
    info = {"moved": [], "skipped": [], "failed": [], "old": str(old), "new": str(new)}
    if do_migrate and old.is_dir():
        info.update(migrate_models(old, new, progress))
    cfg["last_models_dir"] = str(old)
    cfg["models_dir"] = str(new)
    save_config(cfg)
    return info


# ══════════════════════════════════════════════════════════════════
#  体检
# ══════════════════════════════════════════════════════════════════

def doctor(cfg: dict | None = None) -> list:
    cfg = cfg or load_config()
    lines = []

    def add(level, msg):
        lines.append((level, msg))

    add("info", "Python %s（%s）" % (sys.version.split()[0], sys.platform))
    add("info", "工具目录：%s" % TOOL_DIR)
    add("info", "配置文件：%s" % config_path())
    errs = []
    for name, path in (("models.json", MODELS_JSON), ("sources.json", SOURCES_JSON)):
        if path.is_file():
            add("ok", "%s 就绪" % name)
        else:
            errs.append(name)
            add("error", "%s 缺失：%s" % (name, path))
    if not errs:
        try:
            ms = load_models()
            ss = load_sources()
            add("ok", "清单解析成功：%d 个模型 / %d 个源" % (len(ms), len(ss)))
        except DataError as e:
            add("error", str(e))
    d = Path(cfg["models_dir"]).expanduser()
    if d.is_dir():
        add("ok", "模型目录存在：%s" % d)
        try:
            probe = d / ".write_test"
            probe.write_bytes(b"1")
            probe.unlink()
            add("ok", "模型目录可写")
        except Exception as e:
            add("error", "模型目录不可写：%s" % _short_err(e))
    else:
        add("warn", "模型目录不存在（下载时会自动创建）：%s" % d)
    prof = profile_of(cfg)
    add("info", "当前档位：%s（%s）" % (prof["label"], prof["desc"]))
    add("info", "源模式：%s" % cfg.get("source_mode"))
    speed = cfg.get("speed") or {}
    for s in active_sources(cfg):
        v = speed.get(s["id"])
        if v and v.get("ok"):
            add("info", "  %s：实测 %s/s" % (s["name"], human_size(v["bps"])))
        elif v:
            add("warn", "  %s：测速失败（%s）" % (s["name"], v.get("error") or "-"))
        else:
            add("warn", "  %s：还没测速，点一次「重新测速」" % s["name"])
    for st in all_states(d, cfg):
        m = st["model"]
        add("info", "%s：%s，%s / %s"
            % (m["name"], {"ready": "已就绪", "partial": "不完整",
                           "missing": "未下载", "downloading": "下载中"}[st["state"]],
               human_size(st["bytes_on_disk"]), human_size(st["bytes_expected"])))
    return lines


# ══════════════════════════════════════════════════════════════════
#  自检（离线）
# ══════════════════════════════════════════════════════════════════

def selftest() -> int:
    fails = []
    print("== 离线自检 ==")
    try:
        ms = load_models()
        print("  清单模型数：%d" % len(ms))
    except DataError as e:
        fails.append(str(e))
        ms = []
    try:
        ss = load_sources()
        print("  清单源数：%d" % len(ss))
    except DataError as e:
        fails.append(str(e))
        ss = []
    for s in ss:
        if "{repo}" not in s["template"]:
            fails.append("源 %s 的 template 缺少 {repo}" % s["id"])
        if "{remote}" not in s["template"]:
            fails.append("源 %s 的 template 缺少 {remote}" % s["id"])
    no_sha = []
    for m in ms:
        for f in m["files"]:
            if not f.get("sha256"):
                # 小文件（如 tokens.txt）在 HuggingFace 上不走 Git LFS，
                # 官方就没有提供 sha256，这属于正常情况，只记提示不算失败。
                no_sha.append(f["path"])
            elif len(f["sha256"]) != 64:
                fails.append("%s 的 sha256 长度不对" % f["path"])
            if not f.get("size"):
                fails.append("%s 没有 size" % f["path"])
    for k, p in PROFILES.items():
        if not p.get("desc"):
            fails.append("档位 %s 缺 desc" % k)
    if DEFAULT_PROFILE not in PROFILES:
        fails.append("默认档位不在 PROFILES 里")
    # 配置往返
    cfg = default_config()
    if not Path(cfg["models_dir"]):
        fails.append("默认模型目录为空")
    # 大小格式化
    if human_size(1024) != "1.0 KB":
        fails.append("human_size 异常：%s" % human_size(1024))
    # 源码里不得出现写死的盘符 / 用户名 / 绝对路径（防硬编码回归）
    # 做法：扫自己的源码文本，而不是把某个具体路径写在这里对比
    import re as _re
    src_files = [TOOL_DIR / "模型下载.py", TOOL_DIR / "模型管理器.py"]
    # 盘符路径：X:\ 或 X:/ ；用户目录：/home/xxx、/Users/xxx
    pat_drive = _re.compile(r"""["' ][A-Za-z]:[\\/]""")
    pat_home = _re.compile(r"""["' ]/(?:home|Users)/[A-Za-z0-9._-]+/""")
    for sp in src_files:
        if not sp.is_file():
            continue
        try:
            text = sp.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        for i, line in enumerate(text.splitlines(), 1):
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            if pat_drive.search(line) or pat_home.search(line):
                fails.append("%s:%d 疑似写死路径：%s"
                             % (sp.name, i, stripped[:70]))
    if fails:
        print("  失败 %d 项：" % len(fails))
        for f in fails:
            print("    - %s" % f)
        return 1
    if no_sha:
        print("  提示：%d 个小文件在 HuggingFace 上无 LFS 哈希，只做大小校验"
              % len(no_sha))
    print("  全部通过")
    return 0


# ══════════════════════════════════════════════════════════════════
#  CLI
# ══════════════════════════════════════════════════════════════════

def _say(evt):
    e = evt.get("event")
    if e == "progress":
        d, t = evt.get("done") or 0, evt.get("total") or 0
        pct = ("%5.1f%%" % (d * 100.0 / t)) if t else "  ?  "
        sys.stdout.write("\r  %-40s %s %s/%s %s/s   "
                         % (evt.get("label", "")[:40], pct,
                            human_size(d), human_size(t),
                            human_size(evt.get("bps") or 0)))
        sys.stdout.flush()
    elif e == "log":
        sys.stdout.write("\n  [%s] %s\n" % (evt.get("level", "info"), evt.get("message")))
        sys.stdout.flush()
    elif e == "probe_start":
        sys.stdout.write("  测速 %s …" % evt.get("name"))
        sys.stdout.flush()
    elif e == "probe_done":
        r = evt.get("result") or {}
        sys.stdout.write("\r  测速 %-18s %s/s%s\n"
                         % (evt.get("name"),
                            human_size(r.get("bps") or 0),
                            ("  失败：" + r["error"]) if not r.get("ok") else ""))
        sys.stdout.flush()


def cmd_list(args) -> int:
    cfg = load_config()
    states = all_states(cfg=cfg)
    print("模型目录：%s" % cfg["models_dir"])
    print("档位：%s    源模式：%s" % (profile_of(cfg)["label"], cfg.get("source_mode")))
    print("-" * 74)
    lab = {"ready": "已就绪", "partial": "不完整", "missing": "未下载",
           "downloading": "下载中"}
    for st in states:
        m = st["model"]
        print("  %-22s %-6s %s / %s%s"
              % (m["name"], lab[st["state"]],
                 human_size(st["bytes_on_disk"]),
                 human_size(st["bytes_expected"]),
                 "  [必需]" if m.get("required") else ""))
        print("      格式：%s" % "、".join(m["compat"]["formats"]))
    return 0


def cmd_test(args) -> int:
    cfg = load_config()
    print("实测各源速度（不是写死的数字）…")
    res = test_sources(cfg, _say)
    ok = [k for k, v in res.items() if v.get("ok")]
    print("-" * 74)
    for sid, v in sorted(res.items(), key=lambda kv: -(kv[1].get("bps") or 0)):
        print("  %-18s %10s/s  %s" % (sid, human_size(v.get("bps") or 0),
                                      "OK" if v.get("ok") else v.get("error")))
    return 0 if ok else 1


def cmd_download(args) -> int:
    cfg = load_config()
    models = load_models()
    if args.name == "all":
        targets = [m for m in models if m.get("required") or args.all]
    else:
        targets = [m for m in models if m["id"] == args.name]
        if not targets:
            print("没有这个模型：%s（可用：%s）"
                  % (args.name, "、".join(m["id"] for m in models)), file=sys.stderr)
            return 2
    print("将下载：%s" % "、".join(m["name"] for m in targets))
    anyok = False
    for m in targets:
        print("\n== %s ==" % m["name"])
        r = download_model(cfg, m, _say, threading.Event())
        if r["ok"]:
            anyok = True
        else:
            for path, info in r["files"].items():
                if not info["ok"]:
                    print("\n  失败：%s — %s" % (path, info["message"]))
    print()
    return 0 if anyok else 1


def cmd_verify(args) -> int:
    cfg = load_config()
    models_dir = Path(cfg["models_dir"]).expanduser()
    bad = 0
    for m in load_models():
        print("== %s ==" % m["name"])
        for f in m["files"]:
            p = models_dir / f["path"]
            ok, why = _file_ok(p, f, True)
            print("  %-42s %s" % (f["path"], "OK" if ok else why))
            if not ok:
                bad += 1
    return 0 if bad == 0 else 1


def cmd_migrate(args) -> int:
    cfg = load_config()
    old = Path(cfg["models_dir"]).expanduser()
    new = Path(args.to).expanduser()
    r = migrate_models(old, new, lambda e: print("  迁移 %s" % e.get("path")))
    print("迁移完成：成功 %d，跳过 %d，失败 %d"
          % (len(r["moved"]), len(r["skipped"]), len(r["failed"])))
    for f in r["failed"]:
        print("  失败 %s：%s" % (f["path"], f["error"]))
    if args.keep_config is False:
        pass
    if not r["failed"]:
        cfg["last_models_dir"] = str(old)
        cfg["models_dir"] = str(new)
        save_config(cfg)
        print("配置里的模型目录已更新为：%s" % new)
    return 0 if not r["failed"] else 1


def cmd_doctor(args) -> int:
    for level, msg in doctor():
        mark = {"ok": "[OK]  ", "warn": "[注意]", "error": "[错误]",
                "info": "[信息]"}.get(level, "[信息]")
        print("%s %s" % (mark, msg))
    return 0


def cmd_selftest(args) -> int:
    return selftest()


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="模型下载", description="%s 命令行内核 v%s" % (APP_NAME, APP_VERSION))
    p.add_argument("--version", action="version", version=APP_VERSION)
    sub = p.add_subparsers(dest="cmd")

    sub.add_parser("list", help="列出模型与状态")

    t = sub.add_parser("test", help="实测各源速度")
    t.add_argument("--bytes", type=int, default=None, help="测速采样字节数")

    d = sub.add_parser("download", help="下载模型")
    d.add_argument("name", help="模型 id，或 all 表示下载必需模型")
    d.add_argument("--all", action="store_true", help="配合 all，表示连可选模型一起")

    sub.add_parser("verify", help="校验完整性（含 sha256）")

    m = sub.add_parser("migrate", help="把模型迁到新目录")
    m.add_argument("--to", required=True, help="新的模型目录")
    m.add_argument("--keep-config", action="store_true",
                   help="只搬文件，不改配置")

    sub.add_parser("doctor", help="环境体检")
    sub.add_parser("selftest", help="离线自检")
    return p


def main(argv=None) -> int:
    # Windows 控制台常是 GBK，强制 UTF-8 输出避免中文乱码
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    args = build_parser().parse_args(argv)
    if not args.cmd:
        build_parser().print_help()
        return 3
    table = {
        "list": cmd_list, "test": cmd_test, "download": cmd_download,
        "verify": cmd_verify, "migrate": cmd_migrate, "doctor": cmd_doctor,
        "selftest": cmd_selftest,
    }
    try:
        return table[args.cmd](args)
    except DataError as e:
        print("数据错误：%s" % e, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\n已取消", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
