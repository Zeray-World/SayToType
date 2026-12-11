#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
主窗口 —— 左侧导航，两页：主页（模型管理）/ 语音输入。

视觉沿用 UI设计_新Key 风格：浅灰底、白卡片、淡蓝选中胶囊、彩色状态标签。
公共组件从 widgets 导入，避免与 pages 循环依赖。
"""

from __future__ import annotations

import os
import queue
import threading
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import messagebox

from voice import catalog, config as C, recognizer as R
from voice.widgets import Card, F, K, Pill, flat_button, pick_font, set_family

APP_TITLE = "语音输入工具"


class MainWindow(tk.Tk):
    def __init__(self):
        super().__init__()
        set_family(pick_font())
        self.title(APP_TITLE)
        self.configure(bg=K["bg"])
        self.geometry("1180x780")
        self.minsize(1040, 680)

        self.cfg = C.load_config()
        C.ensure_dirs()

        try:
            self.catalog = catalog.load_catalog()
        except catalog.CatalogError as e:
            messagebox.showerror(APP_TITLE, str(e))
            raise

        self.engine = None
        self.tray = None
        self.hotkey = None
        self._eng_thread = None
        # 后台线程 → 主线程的 UI 任务队列。
        # 后台线程只 put，不碰任何 Tk 对象；主线程定期 get 并执行。
        self._ui_q = queue.Queue()
        self._build()
        self._init_tray_and_hotkey()
        self.show_page("home")
        self._pump_ui()
        # 勾了「启动时自动启动」就等窗口出来后自动拉引擎
        self.after(400, self._maybe_autostart)

    # ---------- 跨线程 UI 调度 ----------
    def ui_call(self, fn):
        """后台线程调用它把 fn 交给主线程执行。它本身不触碰 Tk。"""
        self._ui_q.put(fn)

    def _pump_ui(self):
        """主线程轮询任务队列。每 40ms 一次，足够跟手。"""
        # 窗口销毁后 Tk 仍可能触发一次已排队的 after 回调，
        # 那时再调 after 会报 invalid command name。先检查窗口是否还在。
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return
        try:
            budget = 200          # 一次最多处理多少条，防止长时间卡住事件循环
            while budget > 0:
                try:
                    fn = self._ui_q.get_nowait()
                except queue.Empty:
                    break
                budget -= 1
                try:
                    fn()
                except Exception:
                    pass
        finally:
            try:
                if self.winfo_exists():
                    self.after(40, self._pump_ui)
            except Exception:
                pass

    # ---------- 托盘 / 热键 ----------
    def _init_tray_and_hotkey(self):
        from voice.audio import make_default_icon, make_default_sounds
        from voice.tray_hotkey import Hotkey, Tray

        make_default_sounds()
        make_default_icon()          # ICO 缺失时补一个，保证托盘有图

        # 窗口图标也用那个 ICO（和原程序一致）
        try:
            if C.ICON_FILE.is_file():
                self.iconbitmap(str(C.ICON_FILE))
        except Exception:
            pass

        self.tray = Tray(
            ui_call=lambda fn: self.after(0, fn),
            on_open=self._show_from_tray,
            on_toggle=self._toggle_enabled,
            on_quit=self.quit_app,
            is_enabled=lambda: self.cfg.get("enabled", True),
        )
        if self.cfg.get("tray_enabled", True):
            self.tray.start("语音输入 · 待机")
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        # 热键需要引擎，先建引擎实例（不加载模型，很轻）
        eng = self.ensure_engine()
        self.hotkey = Hotkey(self.cfg, eng, log=self._log)
        self.hotkey.start()

    def _log(self, msg):
        C.log(msg)
        try:
            if self.page_voice.winfo_exists():
                self.page_voice.log(msg)
        except Exception:
            pass

    def _show_from_tray(self):
        self.deiconify()
        self.lift()
        self.focus_force()

    def _toggle_enabled(self):
        on = not self.cfg.get("enabled", True)
        self.cfg["enabled"] = on
        C.save_config(self.cfg)
        eng = self.ensure_engine()
        eng.enabled = on
        self._log("已%s" % ("启用" if on else "暂停"))

    def on_close(self):
        """关闭窗口默认收进托盘，不退出（和原程序一致）。"""
        if self.cfg.get("tray_enabled", True) and self.tray is not None:
            self.withdraw()
            self._log("窗口已收起，程序仍在托盘运行（热键可用）")
        else:
            self.quit_app()

    def quit_app(self):
        try:
            if self.hotkey is not None:
                self.hotkey.stop()
        except Exception:
            pass
        try:
            if self.engine is not None:
                self.engine.shutdown()
        except Exception:
            pass
        try:
            if self.tray is not None:
                self.tray.stop()
        except Exception:
            pass
        C.save_config(self.cfg)
        self.destroy()

    def reload_hotkey(self):
        try:
            if self.hotkey is not None:
                self.hotkey.stop()
            from voice.tray_hotkey import Hotkey
            self.hotkey = Hotkey(self.cfg, self.ensure_engine(), log=self._log)
            self.hotkey.start()
        except Exception as e:
            self._log("热键重载失败：%s" % e)

    # ---------- 引擎启停 ----------
    def engine_running(self):
        return self.engine is not None and not self.engine.loading

    def start_engine(self, model):
        """加载模型 + 开麦克风 + 起工作线程。返回是否成功启动。"""
        eng = self.ensure_engine()
        if self._eng_thread is not None and self._eng_thread.is_alive():
            return True

        def work():
            ok = eng.load_model(model)
            if ok:
                eng.start_audio_stream()
                if eng.worker is None:
                    eng.start_worker()
                self.ui_call(lambda: self._on_engine_started(model))
            else:
                self.ui_call(lambda: self._on_engine_failed())

        eng.loading = True
        self.page_voice.set_state("loading")
        self._eng_thread = threading.Thread(target=work, daemon=True)
        self._eng_thread.start()
        return True

    def _on_engine_started(self, model):
        self.page_voice.set_state("idle")
        self.page_voice.start_btn.config(text="停止引擎")
        self._log("引擎已启动：%s（热键 %s）"
                  % (model["name"], self.cfg.get("hotkey", "f9")))
        if self.tray is not None:
            self.tray.set_state("idle", "待机")

    def _on_engine_failed(self):
        self.page_voice.set_state("error")
        self.page_voice.start_btn.config(text="启动引擎")
        if self.tray is not None:
            self.tray.set_state("error", "出错")

    def stop_engine(self):
        if self.engine is not None:
            self.engine.shutdown()
            self.engine.loading = True
            self._eng_thread = None
        # 界面必须跟着更新，否则会出现「引擎已停但按钮还写着停止引擎、
        # 状态还显示待命」的错乱，用户会以为没停下来。
        try:
            self.page_voice.start_btn.config(text="启动引擎")
            self.page_voice.set_state("off")
        except Exception:
            pass
        if self.tray is not None:
            self.tray.set_state("off", "已停止")
        self._log("引擎已停止，热键暂停响应")

    def _maybe_autostart(self):
        if not self.cfg.get("auto_start_engine", False):
            return
        m = self.page_voice._current_model()
        if m is None:
            self._log("已勾选自动启动，但还没选模型，跳过")
            return
        root = Path(self.cfg.get("models_root") or C.MODELS_DIR)
        ok, why = R.check_ready(root, m)
        if not ok:
            self._log("自动启动跳过：%s" % why)
            return
        self._log("按设置自动启动引擎：%s" % m["name"])
        self.start_engine(m)

    # ---------- 骨架 ----------
    def _build(self):
        shell = tk.Frame(self, bg=K["bg"])
        shell.pack(fill="both", expand=True)

        side = tk.Frame(shell, bg=K["card"], width=200)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        self._sidebar(side)

        right = tk.Frame(shell, bg=K["bg"])
        right.pack(side="left", fill="both", expand=True)
        head = tk.Frame(right, bg=K["bg"])
        head.pack(fill="x", padx=22, pady=(16, 8))
        self.title_lbl = tk.Label(head, text="", bg=K["bg"], fg=K["text"],
                                  font=F(18, True), anchor="w")
        self.title_lbl.pack(fill="x")
        self.sub_lbl = tk.Label(head, text="", bg=K["bg"], fg=K["muted"],
                                font=F(9), anchor="w")
        self.sub_lbl.pack(fill="x", pady=(2, 0))
        self.body = tk.Frame(right, bg=K["bg"])
        self.body.pack(fill="both", expand=True, padx=22, pady=(0, 14))

        from voice.pages import HomePage, VoicePage
        self.page_home = HomePage(self.body, self)
        self.page_voice = VoicePage(self.body, self)
        self.pages = {"home": self.page_home, "voice": self.page_voice}

    def _sidebar(self, parent):
        brand = tk.Frame(parent, bg=K["card"])
        brand.pack(fill="x", padx=16, pady=(18, 22))
        tk.Label(brand, text="M", bg=K["blue"], fg="#FFFFFF",
                 font=F(11, True), width=2).pack(side="left")
        tk.Label(brand, text="语音输入工具", bg=K["card"], fg=K["text"],
                 font=F(10, True)).pack(side="left", padx=(9, 0))

        self.nav = {}
        for key, label in (("home", "主页"), ("voice", "语音输入")):
            row = tk.Frame(parent, bg=K["card"], cursor="hand2")
            row.pack(fill="x", padx=10, pady=2)
            bar = tk.Frame(row, bg=K["card"], width=3)
            bar.pack(side="left", fill="y")
            inner = tk.Frame(row, bg=K["card"])
            inner.pack(side="left", fill="x", expand=True, padx=(12, 8), pady=8)
            dot = tk.Label(inner, text="●", bg=K["card"], fg=K["faint"], font=F(8))
            dot.pack(side="left")
            tx = tk.Label(inner, text=label, bg=K["card"], fg=K["text"], font=F(10))
            tx.pack(side="left", padx=(9, 0))
            for w in (row, bar, inner, dot, tx):
                w.bind("<Button-1>", lambda e, k=key: self.show_page(k))
            self.nav[key] = {"row": row, "bar": bar, "inner": inner,
                             "dot": dot, "text": tx}

        foot = tk.Frame(parent, bg=K["card"])
        foot.pack(side="bottom", fill="x", padx=16, pady=12)
        self.side_status = tk.Label(foot, text="", bg=K["card"], fg=K["faint"],
                                    font=F(8), justify="left", anchor="w",
                                    wraplength=168)
        self.side_status.pack(fill="x")

    def show_page(self, key):
        if key not in self.pages:
            return
        for k, w in self.nav.items():
            on = (k == key)
            bg = K["blue_bg"] if on else K["card"]
            for part in ("row", "inner", "dot", "text"):
                w[part].config(bg=bg)
            w["bar"].config(bg=K["blue"] if on else K["card"])
            w["text"].config(fg=K["blue"] if on else K["text"], font=F(10, on))
            w["dot"].config(fg=K["blue"] if on else K["faint"])
        for p in self.pages.values():
            p.pack_forget()
        self.pages[key].pack(fill="both", expand=True)
        if key == "home":
            self.title_lbl.config(text="主页")
            self.sub_lbl.config(text="模型管理 · 分类分页 · 四种排序 · 一键下载")
        else:
            self.title_lbl.config(text="语音输入")
            self.sub_lbl.config(text="热键说话 · 自动上屏 · 模型可切换")
        self.pages[key].on_show()
        self._update_side()

    def _update_side(self):
        try:
            root = Path(self.cfg.get("models_root") or C.MODELS_DIR)
            items = catalog.annotate(root, self.catalog)
            ready = sum(1 for m in items if m["state"] == "ready")
            self.side_status.config(
                text="模型 %d/%d 已就绪\n目录：%s" % (ready, len(items), root.name))
        except Exception:
            pass

    # ---------- 引擎 ----------
    def ensure_engine(self):
        if self.engine is not None:
            return self.engine
        from voice.engine import EngineEvents, VoiceEngine
        from voice.inject import make_injector

        outer = self

        class Ev(EngineEvents):
            """
            引擎的回调都在后台线程（解码线程 / 音频回调线程）里触发。
            Tk 只允许在主线程操作控件；而且连 after() 都不能从后台线程调用
            （会抛 RuntimeError: main thread is not in main loop）。
            所以这里只往线程安全队列里塞函数，由主线程的 _pump_ui 取出来执行。
            """

            def on_state(self, s):
                outer.ui_call(lambda: outer.page_voice.set_state(s))

            def on_log(self, m):
                C.log(m)                       # 写文件不涉及 Tk，可直接调
                outer.ui_call(lambda: outer.page_voice.log(m))

            def on_partial(self, t):
                outer.ui_call(lambda: outer.page_voice.set_partial(t))

            def on_final(self, t):
                outer.ui_call(lambda: outer.page_voice.set_final(t))

            def on_error(self, m):
                outer.ui_call(lambda: outer.page_voice.log("错误：%s" % m, "err"))

        root = Path(self.cfg.get("models_root") or C.MODELS_DIR)
        self.engine = VoiceEngine(self.cfg, root, Ev(), make_injector(self.cfg))
        return self.engine


def main():
    try:
        if os.name == "nt":
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    MainWindow().mainloop()


if __name__ == "__main__":
    main()
