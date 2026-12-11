#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
设置里的三块对话框：
  热词替换   —— 左「原词」→ 右「替换为」+ 每行勾选，底部全部生效/全部失效
  线程基准   —— 实测各线程档位耗时，给推荐值
  提示音/图标 —— 替换与恢复
"""

from __future__ import annotations

import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from voice import audio, bench, config as C, hotwords
from voice.widgets import Card, F, K, Pill, flat_button


# ══════════════════════════════════════════════════════
#  热词替换
# ══════════════════════════════════════════════════════
class HotwordEditor(tk.Toplevel):
    """
    左：会被替换掉的原词（模型听错的样子）
    中：小箭头 →
    右：勾选框 + 替换成的内容

    勾选框 = 这一条是否生效。
    底部「全部生效」「全部失效」一次性改所有条目的开关状态。
    """

    def __init__(self, master, on_saved=None):
        super().__init__(master)
        self.on_saved = on_saved
        self.entries = []          # [{"enabled", "wrong", "right"}]
        self.rows = []             # [(frame, var, wrong_entry, right_entry)]

        self.title("热词替换")
        self.configure(bg=K["bg"])
        self.geometry("760x620")
        self.minsize(700, 520)
        self.transient(master)

        hotwords.ensure_file()
        self.entries = hotwords.read_entries()
        self._build()

    def _build(self):
        # 顶部说明
        head = tk.Frame(self, bg=K["bg"])
        head.pack(fill="x", padx=16, pady=(14, 6))
        tk.Label(head, text="热词替换", bg=K["bg"], fg=K["text"],
                 font=F(13, True)).pack(anchor="w")
        tk.Label(head, text="上屏前自动纠正。「原词」留空表示只按读音做模糊保护。"
                            "勾选的行才会生效。",
                 bg=K["bg"], fg=K["muted"], font=F(9),
                 justify="left").pack(anchor="w", pady=(3, 0))

        # 表头
        bar = tk.Frame(self, bg=K["bg"])
        bar.pack(fill="x", padx=16, pady=(8, 2))
        colw = self._column_widths(bar)
        tk.Label(bar, text="原词（会被替换掉）", bg=K["bg"], fg=K["faint"],
                 font=F(8, True), width=colw[0], anchor="w").pack(side="left")
        tk.Label(bar, text="", bg=K["bg"], width=colw[1]).pack(side="left")
        tk.Label(bar, text="替换为", bg=K["bg"], fg=K["faint"],
                 font=F(8, True), width=colw[2], anchor="w").pack(side="left")
        tk.Label(bar, text="生效", bg=K["bg"], fg=K["faint"],
                 font=F(8, True), width=6).pack(side="left")

        # 滚动区
        wrap = tk.Frame(self, bg=K["bg"])
        wrap.pack(fill="both", expand=True, padx=16)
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

        for e in self.entries:
            self._add_row(e)

        # 底部按钮（先建好 count_lbl，再渲染，否则 _render 找不到它）
        foot = tk.Frame(self, bg=K["bg"])
        foot.pack(fill="x", padx=16, pady=12)
        self.count_lbl = tk.Label(foot, text="", bg=K["bg"], fg=K["muted"],
                                  font=F(9))
        self.count_lbl.pack(side="left")

        flat_button(foot, "保存", self._save, "primary").pack(side="right")
        flat_button(foot, "取消", self.destroy, "ghost").pack(
            side="right", padx=(0, 8))
        flat_button(foot, "全部失效", self._disable_all, "quiet").pack(
            side="right", padx=(0, 8))
        flat_button(foot, "全部生效", self._enable_all, "quiet").pack(
            side="right", padx=(0, 8))
        flat_button(foot, "添加一条", self._add_empty, "ghost").pack(
            side="right", padx=(0, 8))

        self._render()

    def _column_widths(self, parent):
        """按窗口宽度分配列宽，避免硬编码像素。"""
        w = 700
        return (24, 3, 24)

    def _wheel(self, e):
        try:
            self.canvas.yview_scroll(int(-1 * (e.delta / 120)), "units")
        except Exception:
            pass

    def _add_row(self, e):
        row = tk.Frame(self.host, bg=K["card"], highlightbackground=K["line"],
                       highlightthickness=1)
        row.pack(fill="x", pady=3)
        inner = tk.Frame(row, bg=K["card"])
        inner.pack(fill="x", padx=8, pady=6)

        wrong_v = tk.StringVar(value=e.get("wrong", ""))
        wl = tk.Entry(inner, textvariable=wrong_v, bg=K["bg"], fg=K["text"],
                      relief="flat", bd=0, font=F(9),
                      highlightbackground=K["line"], highlightthickness=1,
                      insertbackground=K["text"])
        wl.pack(side="left", fill="x", expand=True, ipady=4)

        tk.Label(inner, text="→", bg=K["card"], fg=K["blue"],
                 font=F(12, True)).pack(side="left", padx=8)

        right_v = tk.StringVar(value=e.get("right", ""))
        rl = tk.Entry(inner, textvariable=right_v, bg=K["bg"], fg=K["text"],
                      relief="flat", bd=0, font=F(9),
                      highlightbackground=K["line"], highlightthickness=1,
                      insertbackground=K["text"])
        rl.pack(side="left", fill="x", expand=True, ipady=4)

        en_v = tk.BooleanVar(value=e.get("enabled", True))
        cb = tk.Checkbutton(inner, text="", variable=en_v, bg=K["card"],
                            activebackground=K["card"], selectcolor=K["card"],
                            bd=0, highlightthickness=0, cursor="hand2",
                            command=self._render)
        cb.pack(side="left", padx=(10, 0))

        del_btn = tk.Label(inner, text="×", bg=K["card"], fg=K["faint"],
                           font=F(11, True), cursor="hand2", padx=6)
        del_btn.pack(side="left")
        del_btn.bind("<Button-1>", lambda ev, r=row: self._remove_row(row))

        self.rows.append({"frame": row, "enabled": en_v,
                          "wrong": wrong_v, "right": right_v,
                          "w_entry": wl, "r_entry": rl})

    def _remove_row(self, row):
        for r in list(self.rows):
            if r["frame"] is row:
                self.rows.remove(r)
                break
        row.destroy()
        self._render()

    def _add_empty(self):
        self._add_row({"enabled": True, "wrong": "", "right": ""})
        self._render()
        # 滚到底
        self.canvas.update_idletasks()
        self.canvas.yview_moveto(1.0)
        # 焦点放到新行的输入框
        try:
            self.rows[-1]["w_entry"].focus_set()
        except Exception:
            pass

    # ---------- 批量开关 ----------
    def _enable_all(self):
        for r in self.rows:
            r["enabled"].set(True)
        self._render()

    def _disable_all(self):
        for r in self.rows:
            r["enabled"].set(False)
        self._render()

    def _render(self):
        """按启用状态给行上色，并更新计数。"""
        n_on = 0
        for r in self.rows:
            on = bool(r["enabled"].get())
            if on:
                n_on += 1
            fg = K["text"] if on else K["faint"]
            bg = K["card"] if on else K["gray_bg"]
            r["frame"].config(bg=bg, highlightbackground=K["line"] if on
                              else K["gray_bg"])
            for w in r["frame"].winfo_children():
                w.config(bg=bg)
                for c in w.winfo_children():
                    try:
                        c.config(bg=bg)
                    except Exception:
                        pass
            r["w_entry"].config(bg=K["bg"] if on else K["gray_bg"],
                                fg=fg, state="normal")
            r["r_entry"].config(bg=K["bg"] if on else K["gray_bg"],
                                fg=fg, state="normal")
        self.count_lbl.config(text="共 %d 条，%d 条生效"
                                   % (len(self.rows), n_on))

    # ---------- 保存 ----------
    def _collect(self):
        out = []
        for r in self.rows:
            right = r["right"].get().strip()
            wrong = r["wrong"].get().strip()
            if not right and not wrong:
                continue
            if not right:
                # 只填了原词没填替换词，这条没有意义，跳过
                continue
            out.append({"enabled": bool(r["enabled"].get()),
                        "wrong": wrong, "right": right})
        return out

    def _save(self):
        try:
            data = self._collect()
            hotwords.write_entries(data)
            if self.on_saved:
                self.on_saved(data)
            self.destroy()
        except Exception as e:
            messagebox.showerror("保存失败", str(e), parent=self)


# ══════════════════════════════════════════════════════
#  线程基准测试
# ══════════════════════════════════════════════════════
class ThreadBenchDialog(tk.Toplevel):
    """实测各线程档位的解码耗时，给出推荐值并可直接应用。"""

    def __init__(self, master, model: dict, models_root: Path, on_apply=None):
        super().__init__(master)
        self.model = model
        self.models_root = Path(models_root)
        self.on_apply = on_apply
        self.scores = {}

        self.title("线程基准测试")
        self.configure(bg=K["bg"])
        self.geometry("560x440")
        self.transient(master)
        self.resizable(False, True)
        self._build()

    def _build(self):
        box = tk.Frame(self, bg=K["bg"])
        box.pack(fill="both", expand=True, padx=16, pady=14)

        tk.Label(box, text="线程基准测试", bg=K["bg"], fg=K["text"],
                 font=F(13, True)).pack(anchor="w")
        tk.Label(box, text="用合成音频实测每一档线程的解码耗时。"
                            "耗时差距不大的情况下会推荐线程更少的档位（省 CPU）。",
                 bg=K["bg"], fg=K["muted"], font=F(9),
                 justify="left", wraplength=500).pack(anchor="w", pady=(3, 10))

        Card(box, padx=12, pady=10).pack(fill="x")
        info = tk.Frame(box, bg=K["bg"])
        self.info_lbl = tk.Label(box, text="", bg=K["bg"], fg=K["muted"],
                                 font=F(9), anchor="w")
        self.info_lbl.pack(fill="x", pady=(6, 0))

        self.rows_host = tk.Frame(box, bg=K["bg"])
        self.rows_host.pack(fill="both", expand=True, pady=(8, 0))

        self.pb = ttk.Progressbar(box, mode="determinate", maximum=100)
        self.pb.pack(fill="x", pady=(8, 0))

        self.result_lbl = tk.Label(box, text="", bg=K["bg"], fg=K["text"],
                                   font=F(10, True), anchor="w")
        self.result_lbl.pack(fill="x", pady=(6, 0))

        btns = tk.Frame(self, bg=K["bg"])
        btns.pack(fill="x", padx=16, pady=(0, 14))
        self.run_btn = flat_button(btns, "开始测试", self._run, "primary")
        self.run_btn.pack(side="left")
        self.apply_btn = flat_button(btns, "应用推荐值", self._apply, "ghost")
        self.apply_btn.pack(side="left", padx=(8, 0))
        self.apply_btn.config(state="disabled")
        flat_button(btns, "关闭", self.destroy, "ghost").pack(side="right")

    def _run(self):
        self.run_btn.config(state="disabled", text="测试中…")
        self.pb["value"] = 0
        cands = bench.thread_candidates()
        self.scores = {}

        for w in self.rows_host.winfo_children():
            w.destroy()
        self.row_widgets = {}
        for t in cands:
            r = tk.Frame(self.rows_host, bg=K["card"],
                         highlightbackground=K["line"], highlightthickness=1)
            r.pack(fill="x", pady=2)
            inner = tk.Frame(r, bg=K["card"])
            inner.pack(fill="x", padx=10, pady=5)
            tk.Label(inner, text="%d 线程" % t, bg=K["card"], fg=K["text"],
                     font=F(9, True), width=10, anchor="w").pack(side="left")
            v = tk.Label(inner, text="待测", bg=K["card"], fg=K["faint"],
                         font=F(9), anchor="w")
            v.pack(side="left", fill="x", expand=True)
            self.row_widgets[t] = v

        def work():
            from voice import recognizer as R
            import numpy as np
            import time as _t
            rng = np.random.default_rng(20261208)
            audio_data = (rng.standard_normal(16000 * 3) * 0.02).astype("float32")

            def factory(threads):
                return R.create_offline(self.models_root, self.model, threads)

            for i, t in enumerate(cands):
                try:
                    rec = factory(t)
                    # 预热一次，避免首次分配内存影响计时
                    st = rec.create_stream()
                    st.accept_waveform(16000, audio_data)
                    rec.decode_stream(st)
                    t0 = _t.time()
                    for _ in range(3):
                        st = rec.create_stream()
                        st.accept_waveform(16000, audio_data)
                        rec.decode_stream(st)
                    dt = (_t.time() - t0) / 3
                    self.scores[t] = dt
                    self.after(0, lambda tt=t, dd=dt: self._update_row(tt, dd))
                except Exception as e:
                    self.after(0, lambda tt=t, ee=e: self._update_row(tt, None, ee))
                self.after(0, lambda ii=i: self.pb.configure(
                    value=(ii + 1) * 100.0 / len(cands)))
            self.after(0, self._finish)

        threading.Thread(target=work, daemon=True).start()

    def _update_row(self, t, dt, err=None):
        w = getattr(self, "row_widgets", {}).get(t)
        if not w:
            return
        if dt is None:
            w.config(text="失败：%s" % (err or ""), fg=K["red"])
        else:
            w.config(text="%.3f 秒 / 次" % dt, fg=K["text"])

    def _finish(self):
        self.run_btn.config(state="normal", text="重新测试")
        valid = {k: v for k, v in self.scores.items() if v}
        if not valid:
            self.result_lbl.config(text="全部失败，检查模型是否可用", fg=K["red"])
            return
        best = bench.pick_threads(valid)
        fastest = min(valid, key=valid.get)
        self.info_lbl.config(
            text="最快：%d 线程（%.3f 秒）  推荐：%d 线程"
                 % (fastest, valid[fastest], best))
        self.result_lbl.config(text="推荐使用 %d 线程" % best, fg=K["green"])
        self.apply_btn.config(state="normal")
        self.pb["value"] = 100
        self._recommend = best

    def _apply(self):
        best = getattr(self, "_recommend", None)
        if best and self.on_apply:
            self.on_apply(best)
            self.destroy()


# ══════════════════════════════════════════════════════
#  提示音 / 图标
# ══════════════════════════════════════════════════════
class MediaDialog(tk.Toplevel):
    """提示音与图标的替换、试听、恢复默认。"""

    def __init__(self, master, app, on_refresh=None):
        super().__init__(master)
        self.app = app
        self.on_refresh = on_refresh
        self.title("提示音与图标")
        self.configure(bg=K["bg"])
        self.geometry("600x480")
        self.transient(master)
        self._build()

    def _build(self):
        box = tk.Frame(self, bg=K["bg"])
        box.pack(fill="both", expand=True, padx=16, pady=14)

        # 提示音
        c1 = Card(box, padx=14, pady=12)
        c1.pack(fill="x", pady=(0, 10))
        tk.Label(c1.inner, text="提示音", bg=K["card"], fg=K["text"],
                 font=F(11, True)).pack(anchor="w")
        tk.Label(c1.inner, text="按下热键与松开热键时各播放一个短音。"
                                "支持 wav / mp3。",
                 bg=K["card"], fg=K["muted"], font=F(8)).pack(anchor="w", pady=(2, 8))

        self.press_lbl = tk.Label(c1.inner, text="", bg=K["card"],
                                  fg=K["faint"], font=F(8), anchor="w")
        self.press_lbl.pack(fill="x")
        self.release_lbl = tk.Label(c1.inner, text="", bg=K["card"],
                                    fg=K["faint"], font=F(8), anchor="w")
        self.release_lbl.pack(fill="x")

        r1 = tk.Frame(c1.inner, bg=K["card"])
        r1.pack(fill="x", pady=(8, 0))
        flat_button(r1, "替换提示音…", self._replace_sound, "ghost").pack(side="left")
        flat_button(r1, "试听", self._preview, "quiet").pack(side="left", padx=(8, 0))

        # 图标
        c2 = Card(box, padx=14, pady=12)
        c2.pack(fill="x", pady=(0, 10))
        tk.Label(c2.inner, text="托盘图标", bg=K["card"], fg=K["text"],
                 font=F(11, True)).pack(anchor="w")
        tk.Label(c2.inner, text="只支持 .ico。替换后托盘和窗口图标会立即更新。",
                 bg=K["card"], fg=K["muted"], font=F(8)).pack(anchor="w", pady=(2, 8))
        self.icon_lbl = tk.Label(c2.inner, text="", bg=K["card"],
                                 fg=K["faint"], font=F(8), anchor="w")
        self.icon_lbl.pack(fill="x")
        r2 = tk.Frame(c2.inner, bg=K["card"])
        r2.pack(fill="x", pady=(8, 0))
        flat_button(r2, "替换图标…", self._replace_icon, "ghost").pack(side="left")

        # 恢复
        c3 = Card(box, padx=14, pady=12)
        c3.pack(fill="x")
        tk.Label(c3.inner, text="恢复内置", bg=K["card"], fg=K["text"],
                 font=F(11, True)).pack(anchor="w")
        tk.Label(c3.inner, text="把提示音和图标恢复成程序自带的版本。"
                                "热词和你的其他设置不受影响。",
                 bg=K["card"], fg=K["muted"], font=F(8)).pack(anchor="w", pady=(2, 8))
        flat_button(c3.inner, "恢复默认", self._restore, "danger").pack(anchor="w")

        btns = tk.Frame(self, bg=K["bg"])
        btns.pack(fill="x", padx=16, pady=(0, 14))
        flat_button(btns, "关闭", self.destroy, "ghost").pack(side="right")

        self._refresh_labels()

    def _refresh_labels(self):
        for which, lbl, name in (("press", self.press_lbl, "按下"),
                                 ("release", self.release_lbl, "松开")):
            p = audio.current_audio_path(which)
            lbl.config(text="%s提示音：%s" % (name, p.name if p else "缺失（会自动生成）"))
        self.icon_lbl.config(
            text="当前图标：%s" % (C.ICON_FILE.name if C.ICON_FILE.is_file()
                                   else "缺失（会自动生成）"))

    def _replace_sound(self):
        start = filedialog.askopenfilename(
            title="选择「按下时」播放的音频",
            filetypes=[("音频文件", "*.wav *.mp3"), ("所有文件", "*.*")],
            parent=self)
        if not start:
            return
        stop = filedialog.askopenfilename(
            title="选择「松开时」播放的音频",
            filetypes=[("音频文件", "*.wav *.mp3"), ("所有文件", "*.*")],
            parent=self)
        if not stop:
            return
        try:
            audio.replace_sound("press", start)
            audio.replace_sound("release", stop)
            audio.play_sound("press", self.app.cfg)
            self._refresh_labels()
            messagebox.showinfo("完成", "提示音已替换。", parent=self)
        except Exception as e:
            messagebox.showerror("替换失败", str(e), parent=self)

    def _preview(self):
        audio.play_sound("press", dict(self.app.cfg, sound_enabled=True))

    def _replace_icon(self):
        path = filedialog.askopenfilename(
            title="选择托盘图标（.ico）",
            filetypes=[("图标文件", "*.ico"), ("所有文件", "*.*")],
            parent=self)
        if not path:
            return
        try:
            audio.replace_icon(path)
            if self.app.tray is not None:
                self.app.tray.refresh()
            try:
                self.app.iconbitmap(str(C.ICON_FILE))
            except Exception:
                pass
            self._refresh_labels()
            messagebox.showinfo("完成", "图标已替换，托盘已更新。", parent=self)
        except Exception as e:
            messagebox.showerror("这个 ico 打不开", str(e), parent=self)

    def _restore(self):
        if not messagebox.askyesno(
                "恢复默认",
                "会把提示音和图标恢复成内置版本。\n热词表和你的其他设置不受影响。\n\n继续吗？",
                parent=self):
            return
        try:
            audio.restore_defaults()
            if self.app.tray is not None:
                self.app.tray.refresh()
            try:
                self.app.iconbitmap(str(C.ICON_FILE))
            except Exception:
                pass
            self._refresh_labels()
            messagebox.showinfo("完成", "已恢复内置提示音和图标。", parent=self)
        except Exception as e:
            messagebox.showerror("恢复失败", str(e), parent=self)
