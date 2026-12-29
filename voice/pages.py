#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""两个分页：主页（模型管理）+ 语音输入。"""

from __future__ import annotations

import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from voice import catalog, config as C, recognizer as R
from .widgets import Card, F, K, Pill, flat_button, human_size




# ══════════════════════════════════════════════════════════
#  主页：模型管理
# ══════════════════════════════════════════════════════════
class HomePage(tk.Frame):
    def __init__(self, master, app):
        super().__init__(master, bg=K["bg"])
        self.app = app
        self.sort_mode = "default"
        self.cat = "offline"
        self.busy = False
        self.rows = {}
        self._build()

    def _build(self):
        # 统计条
        stats = tk.Frame(self, bg=K["bg"])
        stats.pack(fill="x", pady=(0, 12))
        self.stat = {}
        for key, label in (("ready", "已就绪"), ("missing", "未下载"),
                           ("size", "占用空间"), ("total", "模型总数")):
            c = Card(stats, padx=14, pady=10)
            c.pack(side="left", fill="x", expand=True,
                   padx=(0 if key == "ready" else 9, 0))
            tk.Label(c.inner, text=label, bg=K["card"], fg=K["muted"],
                     font=F(8)).pack(anchor="w")
            v = tk.Label(c.inner, text="-", bg=K["card"], fg=K["text"],
                         font=F(15, True))
            v.pack(anchor="w", pady=(3, 0))
            self.stat[key] = v

        # 分页标签 + 排序
        bar = tk.Frame(self, bg=K["bg"])
        bar.pack(fill="x", pady=(0, 8))
        self.tabs = {}
        tabs_box = tk.Frame(bar, bg=K["bg"])
        tabs_box.pack(side="left")
        for c in catalog.categories(self.app.catalog):
            btn = tk.Label(tabs_box, text=c["name"], bg=K["card"], fg=K["muted"],
                           font=F(9, True), padx=12, pady=5, cursor="hand2",
                           highlightbackground=K["line"], highlightthickness=1)
            btn.pack(side="left", padx=(0, 6))
            btn.bind("<Button-1>", lambda e, cid=c["id"]: self.set_cat(cid))
            self.tabs[c["id"]] = btn

        sort_box = tk.Frame(bar, bg=K["bg"])
        sort_box.pack(side="right")
        tk.Label(sort_box, text="排序", bg=K["bg"], fg=K["muted"],
                 font=F(8)).pack(side="left", padx=(0, 6))
        self.sort_var = tk.StringVar()
        self.sort_combo = ttk.Combobox(
            sort_box, textvariable=self.sort_var, state="readonly",
            width=16, font=F(9),
            values=[m[1] for m in catalog.SORT_MODES])
        self.sort_combo.pack(side="left")
        self.sort_combo.bind("<<ComboboxSelected>>", lambda e: self._on_sort())

        # 列表（可滚动）
        wrap = tk.Frame(self, bg=K["bg"])
        wrap.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(wrap, bg=K["bg"], highlightthickness=0, bd=0)
        vsb = ttk.Scrollbar(wrap, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=vsb.set)
        vsb.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.host = tk.Frame(self.canvas, bg=K["bg"])
        self._win = self.canvas.create_window((0, 0), window=self.host, anchor="nw")
        self.host.bind("<Configure>", lambda e: self.canvas.configure(
            scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(
            self._win, width=e.width))
        self.canvas.bind("<Enter>", lambda e: self.canvas.bind_all(
            "<MouseWheel>", self._wheel))
        self.canvas.bind("<Leave>", lambda e: self.canvas.unbind_all("<MouseWheel>"))

        # 日志
        logc = Card(self, padx=12, pady=8)
        logc.pack(fill="x", pady=(10, 0))
        tk.Label(logc.inner, text="运行日志", bg=K["card"], fg=K["muted"],
                 font=F(8, True)).pack(anchor="w")
        self.logbox = tk.Text(logc.inner, height=5, bg=K["card"], fg=K["text"],
                              bd=0, relief="flat", font=F(9), wrap="word",
                              highlightthickness=0)
        self.logbox.pack(fill="x", pady=(4, 0))
        for t, c in (("ok", K["green"]), ("warn", K["amber"]),
                     ("err", K["red"]), ("info", K["muted"])):
            self.logbox.tag_config(t, foreground=c)

    def _wheel(self, e):
        try:
            self.canvas.yview_scroll(int(-1 * (e.delta / 120)), "units")
        except Exception:
            pass

    def _on_sort(self):
        label = self.sort_var.get()
        for key, name, _ in catalog.SORT_MODES:
            if name == label:
                self.sort_mode = key
                break
        self.render()

    def set_cat(self, cid):
        self.cat = cid
        self.render()

    def on_show(self):
        self.render()

    # ---------- 渲染 ----------
    def render(self):
        root = Path(self.app.cfg.get("models_root") or C.MODELS_DIR)
        items = catalog.annotate(root, self.app.catalog)

        ready = sum(1 for m in items if m["state"] == "ready")
        used = sum(m["bytes_on_disk"] for m in items)
        self.stat["ready"].config(text=str(ready))
        self.stat["missing"].config(text=str(len(items) - ready))
        self.stat["size"].config(text=human_size(used))
        self.stat["total"].config(text=str(len(items)))

        for cid, btn in self.tabs.items():
            on = (cid == self.cat)
            btn.config(bg=K["blue_bg"] if on else K["card"],
                       fg=K["blue"] if on else K["muted"])
        for key, name, _ in catalog.SORT_MODES:
            if key == self.sort_mode:
                self.sort_var.set(name)

        show_badge = catalog.show_downloaded_badge(self.sort_mode)
        sub = [m for m in items if m.get("category") == self.cat]
        sub = catalog.sort_models(sub, self.sort_mode)

        for w in self.host.winfo_children():
            w.destroy()
        self.rows.clear()
        if not sub:
            tk.Label(self.host, text="这个分页下还没有模型", bg=K["bg"],
                     fg=K["muted"], font=F(9)).pack(pady=24)
            return
        for m in sub:
            self._row(m, show_badge)

    def _row(self, m, show_badge):
        card = Card(self.host, padx=14, pady=11)
        card.pack(fill="x", pady=(0, 8))
        inner = card.inner

        top = tk.Frame(inner, bg=K["card"])
        top.pack(fill="x")
        left = tk.Frame(top, bg=K["card"])
        left.pack(side="left", fill="x", expand=True)

        line1 = tk.Frame(left, bg=K["card"])
        line1.pack(fill="x")
        tk.Label(line1, text=m["name"], bg=K["card"], fg=K["text"],
                 font=F(10, True)).pack(side="left")

        # 已下载标签：只在默认排序显示
        if show_badge and m["state"] in ("ready", "partial", "downloading"):
            tone = {"ready": "green", "partial": "amber",
                    "downloading": "blue"}[m["state"]]
            txt = {"ready": "已下载", "partial": "不完整",
                   "downloading": "下载中"}[m["state"]]
            Pill(line1, txt, tone).pack(side="left", padx=(7, 0))

        lang = catalog.lang_label(m.get("langs"))
        Pill(line1, lang, "purple").pack(side="left", padx=(7, 0))
        Pill(line1, human_size(m.get("size_mb", 0) * 1048576), "gray").pack(
            side="left", padx=(7, 0))

        line2 = tk.Frame(left, bg=K["card"])
        line2.pack(fill="x", pady=(3, 0))
        tk.Label(line2, text=m.get("desc", ""), bg=K["card"], fg=K["muted"],
                 font=F(8)).pack(side="left")
        tk.Label(line2, text="  精度 %d · 速度 %d · 平衡 %d"
                            % (m["_quality"], m["_speed"], m["_balanced"]),
                 bg=K["card"], fg=K["faint"], font=F(8)).pack(side="left")

        right = tk.Frame(top, bg=K["card"])
        right.pack(side="right")
        btn = flat_button(right, self._btn_text(m),
                          lambda mm=m: self._download(mm))
        btn.pack(side="right", padx=(8, 0))

        # 第三行：实测占用 + 证据
        line3 = tk.Frame(inner, bg=K["card"])
        line3.pack(fill="x", pady=(6, 0))
        tk.Label(line3, text="%s / %s" % (human_size(m["bytes_on_disk"]),
                                          human_size(m["bytes_expected"])),
                 bg=K["card"], fg=K["text"], font=F(8, True)).pack(side="left")
        ev = m.get("evidence")
        if ev:
            tk.Label(line3, text="  · %s" % ev, bg=K["card"], fg=K["faint"],
                     font=F(8), anchor="w").pack(side="left", fill="x", expand=True)

        self.rows[m["id"]] = btn

    def _btn_text(self, m):
        return {"ready": "重新下载", "partial": "继续下载",
                "downloading": "继续下载", "missing": "下载"}[m["state"]]

    # ---------- 下载 ----------
    def log(self, msg, level="info"):
        self.logbox.insert("end", msg + "\n", level)
        self.logbox.see("end")

    def _download(self, m):
        """复用模型管理器的下载内核，保证断点续传与校验都一致。"""
        if self.busy:
            messagebox.showinfo("提示", "正在下载中，请等当前任务结束。")
            return
        compat = m.get("compat") or {}
        msg = ["模型：%s" % m["name"],
               "架构：%s（%s）" % (m.get("arch"), R.arch_spec(m["arch"])["label"]),
               "语言：%s" % catalog.lang_label(m.get("langs")),
               "",
               "【文件清单】"]
        for f in m["files"]:
            msg.append("  %-46s %s" % (Path(f["path"]).name, human_size(f.get("size"))))
        msg.append("  合计 %s" % human_size(sum(f.get("size", 0) for f in m["files"])))
        msg.append("")
        msg.append("说明：%s" % (m.get("notes") or "-"))
        msg.append("数据来源：%s" % (m.get("evidence") or "-"))
        if not messagebox.askokcancel("确认下载 · %s" % m["name"], "\n".join(msg)):
            return
        self.busy = True
        self.rows[m["id"]].config(text="下载中…", state="disabled")
        self.log("开始下载：%s" % m["name"], "ok")

        def work():
            try:
                import sys
                mm = Path(__file__).resolve().parent.parent / "模型管理器"
                sys.path.insert(0, str(mm))
                from importlib import import_module
                engine = import_module("模型下载")

                cfg = engine.load_config()
                cfg["models_dir"] = str(Path(self.app.cfg.get("models_root") or C.MODELS_DIR))
                raw = {"id": m["id"], "name": m["name"], "files": m["files"],
                       "arch": m["arch"], "compat": m.get("compat") or {}}
                res = engine.download_model(cfg, raw, self._on_evt, threading.Event())
                if res["ok"]:
                    self._ui(lambda: self.log("完成：%s" % m["name"], "ok"))
                else:
                    for p, info in res["files"].items():
                        if not info["ok"]:
                            self._ui(lambda t="%s：%s" % (p, info["message"]):
                                     self.log(t, "err"))
            except Exception as e:
                # 默认参数绑定异常值：except 退出后 e 会被 Python 清除，延迟执行再引用会 NameError
                self._ui(lambda e=e: self.log("下载异常：%s" % e, "err"))
            finally:
                self._ui(self._done)

        threading.Thread(target=work, daemon=True).start()

    def _on_evt(self, evt):
        e = evt.get("event")
        if e == "log":
            self._ui(lambda: self.log(evt.get("message", ""),
                                      evt.get("level", "info")))
        elif e == "progress":
            d, t = evt.get("done") or 0, evt.get("total") or 0
            if t:
                self._ui(lambda: self._set_progress(d / t))

    def _set_progress(self, frac):
        pass  # 行内进度条按需扩展；先只更新按钮文案

    def _ui(self, fn):
        try:
            self.after(0, fn)
        except Exception:
            pass

    def _done(self):
        self.busy = False
        self.render()
        self.app._update_side()


# ══════════════════════════════════════════════════════════
#  语音输入页
# ══════════════════════════════════════════════════════════
class VoicePage(tk.Frame):
    def __init__(self, master, app):
        super().__init__(master, bg=K["bg"])
        self.app = app
        self.auto_var = None
        self.out_radios = []
        self._build()

    # ---------- 布局 ----------
    def _build(self):
        top = tk.Frame(self, bg=K["bg"])
        top.pack(fill="x", pady=(0, 10))

        # 状态卡
        c1 = Card(top, padx=16, pady=13)
        c1.pack(side="left", fill="both", expand=True)
        tk.Label(c1.inner, text="当前状态", bg=K["card"], fg=K["muted"],
                 font=F(8)).pack(anchor="w")
        self.state_lbl = tk.Label(c1.inner, text="未启动", bg=K["card"],
                                  fg=K["text"], font=F(15, True))
        self.state_lbl.pack(anchor="w", pady=(3, 0))
        self.hint_lbl = tk.Label(c1.inner, text="选择模型后点「启动引擎」，然后按热键说话",
                                 bg=K["card"], fg=K["faint"], font=F(8))
        self.hint_lbl.pack(anchor="w")

        # 模型卡：左边「选择模型」按钮，右边自动启动勾选
        c2 = Card(top, padx=16, pady=13)
        c2.pack(side="left", fill="both", expand=True, padx=(9, 0))
        head = tk.Frame(c2.inner, bg=K["card"])
        head.pack(fill="x")
        tk.Label(head, text="识别模型", bg=K["card"], fg=K["muted"],
                 font=F(8)).pack(side="left")

        # 右边小勾选：开机自动启动引擎
        self.auto_var = tk.BooleanVar(
            value=bool(self.app.cfg.get("auto_start_engine", False)))
        cb = tk.Checkbutton(
            head, text="启动时自动启动", variable=self.auto_var,
            command=self._on_auto_toggle, bg=K["card"], fg=K["muted"],
            font=F(8), activebackground=K["card"], activeforeground=K["text"],
            selectcolor=K["card"], bd=0, highlightthickness=0, cursor="hand2")
        cb.pack(side="right")

        body = tk.Frame(c2.inner, bg=K["card"])
        body.pack(fill="x", pady=(4, 0))
        self.model_lbl = tk.Label(body, text="请选择模型", bg=K["card"],
                                  fg=K["muted"], font=F(11, True), anchor="w")
        self.model_lbl.pack(side="left")
        self.pick_btn = flat_button(body, "选择模型…", self.pick_model, "ghost")
        self.pick_btn.pack(side="right")

        self.model_sub = tk.Label(c2.inner, text="", bg=K["card"],
                                  fg=K["faint"], font=F(8), anchor="w")
        self.model_sub.pack(fill="x")

        # 操作
        act = tk.Frame(self, bg=K["bg"])
        act.pack(fill="x", pady=(0, 10))
        self.start_btn = flat_button(act, "启动引擎", self.toggle_engine, "primary")
        self.start_btn.pack(side="left")
        flat_button(act, "打开设置", self.open_settings, "ghost").pack(
            side="left", padx=(8, 0))

        # 输出模式（未选模型时整块置灰）
        c_out = Card(self, padx=16, pady=11)
        c_out.pack(fill="x", pady=(0, 10))
        self.out_title = tk.Label(c_out.inner, text="输出模式", bg=K["card"],
                                  fg=K["muted"], font=F(8, True), anchor="w")
        self.out_title.pack(fill="x")
        self.out_hint = tk.Label(
            c_out.inner, text="请先选择模型", bg=K["card"], fg=K["faint"],
            font=F(9), anchor="w")
        self.out_hint.pack(fill="x", pady=(4, 0))
        self.out_row = tk.Frame(c_out.inner, bg=K["card"])

        self.out_var = tk.StringVar(value=self.app.cfg.get("output_mode", "whole"))
        self.out_radios = []
        for v, text, note in (("whole", "整段打印", "松开热键后一次性识别并上屏"),
                              ("stream", "流式输出", "边说边出字，需要流式模型")):
            box = tk.Frame(self.out_row, bg=K["card"])
            box.pack(side="left", padx=(0, 20))
            rb = tk.Radiobutton(
                box, text=text, variable=self.out_var, value=v,
                command=self._on_output_change, bg=K["card"], fg=K["text"],
                font=F(9, True), activebackground=K["card"],
                selectcolor=K["card"], bd=0, highlightthickness=0,
                anchor="w", cursor="hand2")
            rb.pack(anchor="w")
            note_lbl = tk.Label(box, text=note, bg=K["card"], fg=K["faint"],
                                font=F(8), anchor="w")
            note_lbl.pack(anchor="w")
            self.out_radios.append((rb, note_lbl))

        # 结果区
        c3 = Card(self, padx=16, pady=13)
        c3.pack(fill="both", expand=True)
        tk.Label(c3.inner, text="识别结果", bg=K["card"], fg=K["muted"],
                 font=F(8)).pack(anchor="w")
        self.result = tk.Text(c3.inner, height=7, bg=K["card"], fg=K["text"],
                              bd=0, relief="flat", font=F(10), wrap="word",
                              highlightthickness=0)
        self.result.pack(fill="both", expand=True, pady=(5, 0))

        # 日志
        c4 = Card(self, padx=12, pady=8)
        c4.pack(fill="x", pady=(10, 0))
        tk.Label(c4.inner, text="日志", bg=K["card"], fg=K["muted"],
                 font=F(8, True)).pack(anchor="w")
        self.logbox = tk.Text(c4.inner, height=5, bg=K["card"], fg=K["text"],
                              bd=0, relief="flat", font=F(9), wrap="word",
                              highlightthickness=0)
        self.logbox.pack(fill="x", pady=(4, 0))
        for t, col in (("ok", K["green"]), ("warn", K["amber"]),
                       ("err", K["red"]), ("info", K["muted"])):
            self.logbox.tag_config(t, foreground=col)

    # ---------- 模型 ----------
    def _current_model(self):
        """只认用户明确选过的模型；没选过返回 None（不再偷偷塞默认值）。"""
        mid = self.app.cfg.get("model_offline")
        if not mid:
            return None
        return catalog.by_id(self.app.catalog, mid)

    def on_show(self):
        self.refresh_model_area()

    def refresh_model_area(self):
        m = self._current_model()
        if m is None:
            self.model_lbl.config(text="请选择模型", fg=K["muted"])
            self.model_sub.config(text="点右侧「选择模型…」从已下载的模型里挑一个")
        else:
            self.model_lbl.config(text=m["name"], fg=K["text"])
            state = self._state_of(m)
            tail = "" if state == "ready" else "（未下载，需先下载）"
            self.model_sub.config(
                text="%s · %s%s" % (R.arch_spec(m["arch"])["label"],
                                    catalog.lang_label(m.get("langs")), tail))
        self._update_output_mode()

    def _state_of(self, m):
        root = Path(self.app.cfg.get("models_root") or C.MODELS_DIR)
        return catalog.model_state(root, m)["state"]

    def _update_output_mode(self):
        """
        未选模型 → 输出模式**保留显示但整块变灰**，并在上方写「请先选择模型」。
        选了模型 → 恢复可点，提示消失。

        注意：是变灰不是隐藏。隐藏的话用户根本看不到有哪些输出模式，
        也就不知道自己错过了什么功能。
        """
        m = self._current_model()
        has = m is not None
        self.out_row.pack(fill="x", pady=(6, 0))     # 始终显示这一行

        if has:
            self.out_hint.pack_forget()
            self.out_title.config(fg=K["muted"])
            for rb, note in self.out_radios:
                rb.config(state="normal", fg=K["text"], cursor="hand2")
                note.config(fg=K["faint"])
            # 流式需要流式模型，否则那一项单独禁用
            online = R.is_online(m["arch"])
            for rb, note in self.out_radios:
                if rb.cget("value") == "stream" and not online:
                    rb.config(state="disabled", fg=K["faint"], cursor="")
                    note.config(fg=K["faint"])
                    if self.out_var.get() == "stream":
                        self.out_var.set("whole")
        else:
            # 标题上方给出原因
            self.out_hint.pack(fill="x", pady=(3, 0), before=self.out_row)
            self.out_title.config(fg=K["faint"])
            for rb, note in self.out_radios:
                rb.config(state="disabled", fg=K["faint"], cursor="")
                note.config(fg=K["faint"])

    def _on_output_change(self):
        self.app.cfg["output_mode"] = self.out_var.get()
        C.save_config(self.app.cfg)
        self.log("输出模式：%s" % ("整段打印" if self.out_var.get() == "whole"
                                  else "流式输出"), "ok")

    def _on_auto_toggle(self):
        on = bool(self.auto_var.get())
        self.app.cfg["auto_start_engine"] = on
        C.save_config(self.app.cfg)
        self.log("下次启动将自动启动引擎" if on else "已关闭自动启动", "ok")

    def pick_model(self):
        """只列已下载（ready）的模型供选择。"""
        root = Path(self.app.cfg.get("models_root") or C.MODELS_DIR)
        items = catalog.annotate(root, self.app.catalog)
        ready = [m for m in items if m["state"] == "ready"]

        win = tk.Toplevel(self)
        win.title("选择模型")
        win.configure(bg=K["bg"])
        win.geometry("620x520")
        win.transient(self.app)

        tk.Label(win, text="只显示已下载完整的模型。想用别的请先到主页下载。",
                 bg=K["bg"], fg=K["muted"], font=F(9)).pack(
            anchor="w", padx=16, pady=(14, 8))

        wrap = tk.Frame(win, bg=K["bg"])
        wrap.pack(fill="both", expand=True, padx=16)
        canvas = tk.Canvas(wrap, bg=K["bg"], highlightthickness=0, bd=0)
        vsb = ttk.Scrollbar(wrap, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=vsb.set)
        vsb.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        host = tk.Frame(canvas, bg=K["bg"])
        canvas.create_window((0, 0), window=host, anchor="nw", width=570)
        host.bind("<Configure>", lambda e: canvas.configure(
            scrollregion=canvas.bbox("all")))

        if not ready:
            tk.Label(host, text="还没有已下载的模型，请先到主页下载一个。",
                     bg=K["bg"], fg=K["amber"], font=F(9)).pack(pady=20)

        for m in catalog.sort_models(ready, "default"):
            row = tk.Frame(host, bg=K["card"], highlightbackground=K["line"],
                           highlightthickness=1)
            row.pack(fill="x", pady=3)
            inner = tk.Frame(row, bg=K["card"])
            inner.pack(fill="x", padx=11, pady=8)
            left = tk.Frame(inner, bg=K["card"])
            left.pack(side="left", fill="x", expand=True)
            l1 = tk.Frame(left, bg=K["card"])
            l1.pack(fill="x")
            tk.Label(l1, text=m["name"], bg=K["card"], fg=K["text"],
                     font=F(9, True)).pack(side="left")
            Pill(l1, "已下载", "green").pack(side="left", padx=(6, 0))
            Pill(l1, catalog.lang_label(m.get("langs")), "purple").pack(
                side="left", padx=(6, 0))
            if R.is_online(m["arch"]):
                Pill(l1, "流式", "blue").pack(side="left", padx=(6, 0))
            tk.Label(left, text="%s · 精度 %d · 速度 %d"
                                % (R.arch_spec(m["arch"])["label"],
                                   m["_quality"], m["_speed"]),
                     bg=K["card"], fg=K["faint"], font=F(8)).pack(
                anchor="w", pady=(2, 0))

            def choose(mm=m):
                self.app.cfg["model_offline"] = mm["id"]
                C.save_config(self.app.cfg)
                self.refresh_model_area()
                self.log("已选择模型：%s" % mm["name"], "ok")
                win.destroy()

            flat_button(inner, "选用", choose, "primary").pack(side="right")

        btns = tk.Frame(win, bg=K["bg"])
        btns.pack(fill="x", padx=16, pady=12)
        flat_button(btns, "取消", win.destroy, "ghost").pack(side="right")

    # ---------- 状态 ----------
    STATE_TEXT = {"loading": "加载中", "idle": "待命", "rec": "录音中",
                  "think": "识别中", "error": "出错", "off": "已停止",
                  "bench": "校准中"}

    def set_state(self, s):
        self.state_lbl.config(text=self.STATE_TEXT.get(s, s))

    def set_partial(self, t):
        self.result.delete("1.0", "end")
        self.result.insert("end", t)

    def set_final(self, t):
        self.result.insert("end", t)

    def log(self, msg, level="info"):
        self.logbox.insert("end", msg + "\n", level)
        self.logbox.see("end")

    # ---------- 引擎 ----------
    def toggle_engine(self):
        if self.app.engine_running():
            self.app.stop_engine()
            self.start_btn.config(text="启动引擎")
            self.set_state("off")
            return
        m = self._current_model()
        if m is None:
            messagebox.showinfo("请先选择模型", "还没有选择模型。\n\n"
                                "点「选择模型…」从已下载的模型里挑一个。")
            return
        root = Path(self.app.cfg.get("models_root") or C.MODELS_DIR)
        ok, why = R.check_ready(root, m)
        if not ok:
            messagebox.showerror("模型不可用", why)
            return
        if not self.app.start_engine(m):
            return
        self.start_btn.config(text="停止引擎")

    def open_settings(self):
        win = tk.Toplevel(self)
        win.title("设置")
        win.configure(bg=K["bg"])
        win.geometry("640x600")
        win.transient(self.app)

        box = tk.Frame(win, bg=K["bg"])
        box.pack(fill="both", expand=True, padx=18, pady=14)

        def section(title):
            c = Card(box, padx=14, pady=12)
            c.pack(fill="x", pady=(0, 10))
            tk.Label(c.inner, text=title, bg=K["card"], fg=K["text"],
                     font=F(10, True)).pack(anchor="w", pady=(0, 8))
            return c.inner

        # 热键
        s1 = section("热键与触发")
        r1 = tk.Frame(s1, bg=K["card"])
        r1.pack(fill="x", pady=3)
        tk.Label(r1, text="热键", bg=K["card"], fg=K["muted"], font=F(9),
                 width=10, anchor="w").pack(side="left")
        hk = tk.StringVar(value=self.app.cfg.get("hotkey", "f9"))
        tk.Entry(r1, textvariable=hk, width=12, bg=K["bg"], relief="flat",
                 font=F(9), insertbackground=K["text"]).pack(side="left", ipady=4)
        tk.Label(r1, text="如 f9 / f2 / f12 / 单个字母", bg=K["card"],
                 fg=K["faint"], font=F(8)).pack(side="left", padx=(8, 0))

        r2 = tk.Frame(s1, bg=K["card"])
        r2.pack(fill="x", pady=3)
        tk.Label(r2, text="触发方式", bg=K["card"], fg=K["muted"], font=F(9),
                 width=10, anchor="w").pack(side="left")
        mode = tk.StringVar(value=self.app.cfg.get("trigger_mode", "hold"))
        for v, t in (("hold", "按住说话"), ("toggle", "点击说话")):
            tk.Radiobutton(r2, text=t, variable=mode, value=v, bg=K["card"],
                           fg=K["text"], font=F(9), activebackground=K["card"],
                           selectcolor=K["card"], bd=0,
                           highlightthickness=0).pack(side="left", padx=(0, 14))

        # 麦克风
        s2 = section("麦克风")
        r3 = tk.Frame(s2, bg=K["card"])
        r3.pack(fill="x")
        tk.Label(r3, text="输入设备", bg=K["card"], fg=K["muted"], font=F(9),
                 width=10, anchor="w").pack(side="left")
        devs = ["系统默认"] + C.list_input_devices()
        micv = tk.StringVar(value=self.app.cfg.get("mic_device") or "系统默认")
        ttk.Combobox(r3, textvariable=micv, values=devs, state="readonly",
                     width=44, font=F(9)).pack(side="left")

        # 识别
        s3 = section("识别")
        r4 = tk.Frame(s3, bg=K["card"])
        r4.pack(fill="x", pady=3)
        tk.Label(r4, text="语言", bg=K["card"], fg=K["muted"], font=F(9),
                 width=10, anchor="w").pack(side="left")
        langv = tk.StringVar(value=self.app.cfg.get("language", "auto"))
        ttk.Combobox(r4, textvariable=langv, state="readonly", width=14,
                     font=F(9), values=["auto", "zh", "en", "ja", "ko", "yue"]
                     ).pack(side="left")
        tk.Label(r4, text="auto = 让模型自己判断", bg=K["card"], fg=K["faint"],
                 font=F(8)).pack(side="left", padx=(8, 0))

        r5 = tk.Frame(s3, bg=K["card"])
        r5.pack(fill="x", pady=3)
        tk.Label(r5, text="线程", bg=K["card"], fg=K["muted"], font=F(9),
                 width=10, anchor="w").pack(side="left")
        thr = tk.StringVar(value=str(self.app.cfg.get("threads", "auto")))
        ttk.Combobox(r5, textvariable=thr, state="readonly", width=8, font=F(9),
                     values=["auto", "1", "2", "4", "8"]).pack(side="left")
        tk.Label(r5, text="auto = 按 CPU 自动选", bg=K["card"], fg=K["faint"],
                 font=F(8)).pack(side="left", padx=(8, 0))
        flat_button(r5, "基准测试…", lambda: self._open_bench(thr),
                    "quiet").pack(side="left", padx=(10, 0))

        # 行为
        s4 = section("行为")
        sv = tk.BooleanVar(value=self.app.cfg.get("sound_enabled", True))
        tk.Checkbutton(s4, text="播放提示音", variable=sv, bg=K["card"],
                       fg=K["text"], font=F(9), activebackground=K["card"],
                       selectcolor=K["card"], bd=0,
                       highlightthickness=0).pack(anchor="w")
        rv = tk.BooleanVar(value=self.app.cfg.get("restore_clipboard", True))
        tk.Checkbutton(s4, text="上屏后还原剪贴板", variable=rv, bg=K["card"],
                       fg=K["text"], font=F(9), activebackground=K["card"],
                       selectcolor=K["card"], bd=0,
                       highlightthickness=0).pack(anchor="w")
        hv = tk.BooleanVar(value=self.app.cfg.get("hotword_enabled", True))
        tk.Checkbutton(s4, text="启用热词替换", variable=hv, bg=K["card"],
                       fg=K["text"], font=F(9), activebackground=K["card"],
                       selectcolor=K["card"], bd=0,
                       highlightthickness=0).pack(anchor="w")
        tv = tk.BooleanVar(value=self.app.cfg.get("tray_enabled", True))
        tk.Checkbutton(s4, text="关闭窗口时最小化到托盘（常驻后台）",
                       variable=tv, bg=K["card"], fg=K["text"], font=F(9),
                       activebackground=K["card"], selectcolor=K["card"],
                       bd=0, highlightthickness=0).pack(anchor="w")

        # 功能入口
        s5 = section("更多")
        rowa = tk.Frame(s5, bg=K["card"])
        rowa.pack(fill="x")
        flat_button(rowa, "编辑热词…", self._open_hotwords,
                    "ghost").pack(side="left")
        tk.Label(rowa, text="左边原词 → 右边替换成，逐条勾选是否生效",
                 bg=K["card"], fg=K["faint"], font=F(8)).pack(
            side="left", padx=(8, 0))

        rowb = tk.Frame(s5, bg=K["card"])
        rowb.pack(fill="x", pady=(8, 0))
        flat_button(rowb, "提示音与图标…", self._open_media,
                    "ghost").pack(side="left")
        tk.Label(rowb, text="替换按下/松开的提示音，以及托盘 .ico 图标",
                 bg=K["card"], fg=K["faint"], font=F(8)).pack(
            side="left", padx=(8, 0))

        def save():
            cfg = self.app.cfg
            cfg["hotkey"] = (hk.get() or "f9").strip().lower()
            cfg["trigger_mode"] = mode.get()
            cfg["language"] = langv.get()
            cfg["threads"] = thr.get()
            cfg["mic_device"] = "" if micv.get() == "系统默认" else micv.get()
            cfg["sound_enabled"] = bool(sv.get())
            cfg["restore_clipboard"] = bool(rv.get())
            cfg["hotword_enabled"] = bool(hv.get())
            cfg["tray_enabled"] = bool(tv.get())
            C.save_config(cfg)
            self.app.reload_hotkey()
            self.log("设置已保存", "ok")
            win.destroy()

        btns = tk.Frame(win, bg=K["bg"])
        btns.pack(fill="x", padx=18, pady=(0, 14))
        flat_button(btns, "保存", save, "primary").pack(side="right")
        flat_button(btns, "取消", win.destroy, "ghost").pack(side="right", padx=(0, 8))

    # ---------- 设置里的三个功能入口 ----------
    def _open_hotwords(self):
        from voice.settings_ui import HotwordEditor

        def saved(entries):
            n = sum(1 for e in entries if e.get("enabled"))
            self.log("热词已保存：%d 条生效 / 共 %d 条" % (n, len(entries)), "ok")

        HotwordEditor(self.app, on_saved=saved)

    def _open_media(self):
        from voice.settings_ui import MediaDialog

        def refresh():
            self.log("提示音/图标已更新", "ok")

        MediaDialog(self.app, self.app, on_refresh=refresh)

    def _open_bench(self, thr_var=None):
        from voice.settings_ui import ThreadBenchDialog

        m = self._current_model()
        if m is None:
            messagebox.showinfo("提示", "请先选择一个模型，再做基准测试。")
            return
        root = Path(self.app.cfg.get("models_root") or C.MODELS_DIR)
        ok, why = R.check_ready(root, m)
        if not ok:
            messagebox.showerror("模型不可用", why)
            return

        def applied(n):
            self.app.cfg["threads"] = str(n)
            C.save_config(self.app.cfg)
            if thr_var is not None:
                thr_var.set(str(n))
            self.log("已应用推荐线程数：%d" % n, "ok")

        ThreadBenchDialog(self.app, m, root, on_apply=applied)
