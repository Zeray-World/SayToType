# -*- coding: utf-8 -*-
"""一键修复并隔离自检 SayToType 的 5 个问题：

27【高】剪贴板延时恢复无条件覆盖用户 0.35 秒内新复制的内容。
33【中】选流式模型但保持“整段输出”时只加载 stream_recognizer，整段处理只读 recognizer 导致无输出。
34【中】松键后 finish_stream 立即读旧 stream_last，没等补静音后的最终解码完成就结束输出。
35【中】流式纠错导致新结果不以旧文本开头时，把整段当增量追加而不撤销旧文本。
52【一般】下载线程 except 里的 lambda 延迟引用变量 e，退出 except 后执行触发 NameError。

用法：python 一键修复.py
幂等：已修复的文件跳过修改直接自检。自检在独立子进程与临时内存模拟环境中运行，不碰真实剪贴板、键盘、麦克风或模型。
"""

import os
import subprocess
import sys

BASE = os.path.dirname(os.path.abspath(__file__))

INJECT_REPL = [
    (
        "import time\n\n\ndef make_injector(cfg: dict):",
        '''import time


def press_backspace(count: int) -> bool:
    """模拟 Backspace 删除光标前 count 个字符，供流式识别纠错撤掉旧文本。"""
    try:
        count = int(count)
    except Exception:
        return False
    if count <= 0:
        return True
    try:
        from pynput import keyboard
        ctrl = keyboard.Controller()
        for _ in range(count):
            ctrl.press(keyboard.Key.backspace)
            ctrl.release(keyboard.Key.backspace)
        return True
    except Exception:
        return False


def make_injector(cfg: dict):''',
    ),
    (
        '''        if saved is not None:
            def restore():
                time.sleep(0.35)
                try:
                    pyperclip.copy(saved)
                except Exception:
                    pass
            import threading
            threading.Thread(target=restore, daemon=True).start()

    return inject''',
        '''        if saved is not None:
            def restore():
                time.sleep(0.35)
                try:
                    # 仅当剪贴板仍是本次写入的识别文字时才还原；
                    # 用户中途又复制了新内容时保留新内容，不覆盖回去。
                    if pyperclip.paste() != text:
                        return
                    pyperclip.copy(saved)
                except Exception:
                    pass
            import threading
            threading.Thread(target=restore, daemon=True).start()

    inject.backspace = press_backspace
    return inject''',
    ),
]

ENGINE_REPL = [
    (
        '''        self.model = None                   # models.json 里的一条
        self.recognizer = None              # 整段识别器
        self.stream_recognizer = None       # 流式识别器
        self.loaded_model_id = None

        # 流式
        self.stream_obj = None
        self.stream_queue = None
        self.stream_sent = ""
        self.stream_last = ""
        self.stream_lock = threading.Lock()
        self.stream_stop = False''',
        '''        self.model = None                   # models.json 里的一条
        self.recognizer = None              # 整段识别器
        self.stream_recognizer = None       # 流式识别器
        self.loaded_model_id = None
        self.loaded_online = None           # 当前已加载模型是否为流式架构

        # 流式
        self.stream_obj = None
        self.stream_queue = None
        self.stream_sent = ""
        self.stream_last = ""
        self.stream_lock = threading.Lock()
        self.stream_stop = False
        self.stream_stop_event = threading.Event()
        self.stream_active = False
        self.stream_decode_thread = None
        self.stream_pump_thread = None
        self._stream_finish_lock = threading.Lock()''',
    ),
    (
        '''            if online:
                if self.stream_recognizer is not None and self.loaded_model_id == model["id"]:
                    self.threads_used = threads
                    self.loading = False
                    self.ev.on_state("idle")
                    return True
                self.stream_recognizer = R.create_online(
                    self.models_root, model, threads,
                    self.cfg.get("language", "auto"))
            else:
                if self.recognizer is not None and self.loaded_model_id == model["id"]:''',
        '''            if online:
                self.loaded_online = True
                if self.stream_recognizer is not None and self.loaded_model_id == model["id"]:
                    self.threads_used = threads
                    self.loading = False
                    self.ev.on_state("idle")
                    return True
                self.stream_recognizer = R.create_online(
                    self.models_root, model, threads,
                    self.cfg.get("language", "auto"))
            else:
                self.loaded_online = False
                if self.recognizer is not None and self.loaded_model_id == model["id"]:''',
    ),
    (
        '''        self.busy = True
        self.ev.on_state("think")
        self.task_queue.put(audio)
        # 流式模式下，录音一结束就要把流式会话收尾（把剩余文本吐出去并
        # 停掉解码线程）。以前这里只把音频丢给整段识别队列，
        # 流式会话再没人管，_stream_loop 会一直空转下去。
        if self.stream_queue is not None:
            self.finish_stream()''',
        '''        self.busy = True
        self.ev.on_state("think")
        # 流式会话：先同步收尾流式解码线程并吐出剩余尾字，不再把整段音频重复投给离线队列
        if self.stream_queue is not None:
            try:
                self.finish_stream()
            finally:
                self.busy = False
                self.ev.on_state("idle")
            return
        self.task_queue.put(audio)''',
    ),
    (
        '''    def _handle(self, audio):
        if self.recognizer is None:
            self.ev.on_log("识别器还没准备好")
            return''',
        '''    def _handle(self, audio):
        # 流式模型配“整段输出”：只有 stream_recognizer，用流式识别器整段解码补尾字，
        # 不能因为 self.recognizer 为空就丢弃整段录音。
        if self.stream_recognizer is not None and (
                self.loaded_online or self.recognizer is None):
            self._handle_online_whole(audio)
            return
        if self.recognizer is None:
            self.ev.on_log("识别器还没准备好")
            return''',
    ),
    (
        '''        text = self.apply_hotwords(text)
        self.ev.on_final(text)
        if self.injector:
            self.injector(text)

    def apply_hotwords(self, text):''',
        '''        text = self.apply_hotwords(text)
        self.ev.on_final(text)
        if self.injector:
            self.injector(text)

    def _handle_online_whole(self, audio):
        """用流式识别器完成整段（非实时）识别：补静音尾帧 + input_finished 后取全文。"""
        t0 = time.time()
        rec = self.stream_recognizer
        st = rec.create_stream()
        st.accept_waveform(SAMPLE_RATE, audio)
        st.accept_waveform(SAMPLE_RATE, np.zeros(
            int(SAMPLE_RATE * 0.5), dtype="float32"))
        st.input_finished()
        while rec.is_ready(st):
            rec.decode_stream(st)
        text = (rec.get_result(st) or "").strip()
        self.ev.on_log("识别 %.2f 秒音频，用时 %.2f 秒：%s"
                       % (len(audio) / SAMPLE_RATE, time.time() - t0, text))
        if not text:
            return
        text = self.apply_hotwords(text)
        self.ev.on_final(text)
        if self.injector:
            self.injector(text)

    def apply_hotwords(self, text):''',
    ),
    (
        '''    def _begin_stream(self):
        if self.stream_recognizer is None:
            self.ev.on_log("流式模型未加载，本次按整段处理")
            return
        self.stream_queue = queue.Queue(maxsize=200)
        self.stream_sent = ""
        self.stream_last = ""
        self.stream_stop = False
        threading.Thread(target=self._stream_loop, daemon=True).start()
        threading.Thread(target=self._stream_pump, daemon=True).start()

    def _stream_loop(self):
        try:
            rec = self.stream_recognizer
            stream = rec.create_stream()
            self.stream_obj = stream
            while not self.stream_stop:
                try:
                    chunk = self.stream_queue.get(timeout=0.2)
                except queue.Empty:
                    continue
                stream.accept_waveform(SAMPLE_RATE, chunk)''',
        '''    def _begin_stream(self):
        if self.stream_recognizer is None:
            self.ev.on_log("流式模型未加载，本次按整段处理")
            return
        self.stream_queue = queue.Queue(maxsize=200)
        self.stream_sent = ""
        self.stream_last = ""
        self.stream_stop = False
        self.stream_stop_event = threading.Event()
        self.stream_active = True
        self.stream_decode_thread = threading.Thread(target=self._stream_loop, daemon=True)
        self.stream_pump_thread = threading.Thread(target=self._stream_pump, daemon=True)
        self.stream_decode_thread.start()
        self.stream_pump_thread.start()

    def _stream_loop(self):
        self.stream_decode_thread = threading.current_thread()
        q = self.stream_queue
        try:
            rec = self.stream_recognizer
            stream = rec.create_stream()
            self.stream_obj = stream
            # 收完队列里已有分片（含 finish_stream 投入的 None 哨兵）再收尾，避免丢尾音频
            while True:
                try:
                    chunk = q.get(timeout=0.2)
                except queue.Empty:
                    if self.stream_stop:
                        break
                    continue
                if chunk is None:
                    break
                stream.accept_waveform(SAMPLE_RATE, chunk)''',
    ),
    (
        '''    def _stream_pump(self):
        """按配置间隔把增量文本打进光标处。"""
        interval = max(150, int(self.cfg.get("stream_interval_ms", 600))) / 1000.0
        try:
            while not self.stream_stop:
                time.sleep(interval)
                cur = self.stream_last
                with self.stream_lock:
                    sent = self.stream_sent
                    if cur == sent:
                        continue
                    # 只有当前结果是已发内容的延长，才能安全地只补差异
                    if cur.startswith(sent):
                        delta = cur[len(sent):]
                        self.stream_sent = cur
                        if delta.strip():
                            self.ev.on_final(delta)
                            if self.injector:
                                self.injector(delta)
                    else:
                        # 结果被改写（纠错），整段替换代价太大，先跳过本轮
                        pass
        except Exception:
            pass

    def finish_stream(self):
        self.stream_stop = True
        self.stream_queue = None
        rest = self.stream_last
        with self.stream_lock:
            if rest and not rest.startswith(self.stream_sent):
                delta = rest
            else:
                delta = rest[len(self.stream_sent):]
            self.stream_sent = rest
        if delta and delta.strip():
            self.ev.on_final(delta)
            if self.injector:
                self.injector(delta)''',
        '''    def _sync_stream_text(self, cur):
        """把光标处已上屏的 stream_sent 同步到最新 cur。

        正常延长只补差异；模型纠正前文时先 Backspace 撤掉光标后错误片段，再输入新差异。
        注意在 stream_lock 外做键盘/粘贴，避免长延时阻塞其它读状态的线程。
        """
        if not cur:
            return
        with self.stream_lock:
            sent = self.stream_sent or ""
            if cur == sent:
                return
            p = 0
            limit = min(len(sent), len(cur))
            while p < limit and sent[p] == cur[p]:
                p += 1
            erase_n = len(sent) - p
            suffix = cur[p:]
            self.stream_sent = cur

        if erase_n > 0:
            fn = getattr(self.injector, "backspace", None)
            if callable(fn):
                fn(erase_n)
            else:
                from .inject import press_backspace
                press_backspace(erase_n)
        if suffix and suffix.strip():
            self.ev.on_final(suffix)
            if self.injector:
                self.injector(suffix)

    def _stream_pump(self):
        """按配置间隔把增量文本打进光标处。"""
        self.stream_pump_thread = threading.current_thread()
        interval = max(150, int(self.cfg.get("stream_interval_ms", 600))) / 1000.0
        stop_ev = self.stream_stop_event
        try:
            while not self.stream_stop:
                if stop_ev.wait(interval):
                    break
                self._sync_stream_text(self.stream_last)
        except Exception:
            pass

    def finish_stream(self):
        """停止流式会话并等尾字解码完再同步剩余文本（可重复调用，不重复输出）。"""
        with self._stream_finish_lock:
            self.stream_stop = True
            try:
                self.stream_stop_event.set()
            except Exception:
                pass
            q = self.stream_queue
            self.stream_queue = None
            if q is not None:
                try:
                    q.put_nowait(None)
                except Exception:
                    pass

            # 等待解码线程完成补静音 + input_finished 后的最终识别（手动起线程未挂引用时短轮询等待）
            t = self.stream_decode_thread
            deadline = time.time() + 0.5
            while t is None and time.time() < deadline:
                time.sleep(0.01)
                t = self.stream_decode_thread
            if t is not None and t is not threading.current_thread():
                t.join(timeout=10.0)

            tp = self.stream_pump_thread
            if tp is not None and tp is not threading.current_thread():
                tp.join(timeout=2.0)

            rest = self.stream_last
            if rest:
                self._sync_stream_text(rest)
            self.stream_active = False
            self.stream_obj = None''',
    ),
    (
        '''    def shutdown(self):
        self.shutting_down = True
        self.stream_stop = True
        self.close_audio_stream()''',
        '''    def shutdown(self):
        self.shutting_down = True
        self.stream_stop = True
        try:
            self.stream_stop_event.set()
        except Exception:
            pass
        self.close_audio_stream()''',
    ),
]

PAGES_REPL = [
    (
        '''            except Exception as e:
                self._ui(lambda: self.log("下载异常：%s" % e, "err"))''',
        '''            except Exception as e:
                # 默认参数绑定异常值：except 退出后 e 会被 Python 清除，延迟执行再引用会 NameError
                self._ui(lambda e=e: self.log("下载异常：%s" % e, "err"))''',
    ),
]


def _patch(rel_path, replacements, all_markers):
    path = os.path.join(BASE, rel_path)
    raw = open(path, "rb").read()
    crlf = b"\r\n" in raw
    text = raw.decode("utf-8").replace("\r\n", "\n")
    for old, new in replacements:
        if new in text:
            continue
        if text.count(old) != 1:
            raise RuntimeError("%s 代码片段匹配数不是 1（实际 %d），未修改：\n%s"
                               % (rel_path, text.count(old), old[:90]))
        text = text.replace(old, new)
    if not all(m in text for m in all_markers):
        raise RuntimeError("%s 修补后缺少预期标记，未写入" % rel_path)
    out = text.replace("\n", "\r\n") if crlf else text
    new_bytes = out.encode("utf-8")
    if new_bytes != raw:
        with open(path, "wb") as f:
            f.write(new_bytes)
        print("[已修补] %s" % rel_path)
    else:
        print("[跳过] %s 已包含修复" % rel_path)


def apply_patches():
    _patch("voice/inject.py", INJECT_REPL, ["def press_backspace(", "if pyperclip.paste() != text:"])
    _patch("voice/engine.py", ENGINE_REPL, ["def _handle_online_whole(", "def _sync_stream_text(", "self.loaded_online = True"])
    _patch("voice/pages.py", PAGES_REPL, ["self._ui(lambda e=e: self.log("])


def _selftest_child():
    import faulthandler
    import importlib as _il
    import ast
    import queue
    import threading
    import time
    import types
    from pathlib import Path
    from unittest import mock

    faulthandler.dump_traceback_later(60, exit=True)
    sys.path.insert(0, BASE)

    # 模拟剪贴板与 pynput（绝不碰真实剪贴板/键盘）
    clipboard = {"val": "原始", "log": ["原始"]}
    pc = types.ModuleType("pyperclip")

    def pc_copy(s):
        clipboard["val"] = s
        clipboard["log"].append(s)
    pc.copy = pc_copy
    pc.paste = lambda: clipboard["val"]
    sys.modules["pyperclip"] = pc

    pk = types.ModuleType("pynput")
    kbd = types.ModuleType("pynput.keyboard")

    class Key:
        ctrl = "ctrl"
        backspace = "backspace"

    class Ctrl:
        def __init__(self):
            self.backspaces = 0

        def press(self, k):
            if k == Key.backspace:
                self.backspaces += 1

        def release(self, k):
            pass

        def type(self, ch):
            pass

        class _P:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                pass

        def pressed(self, k):
            return self._P(k)
    kbd.Key = Key
    kbd.Controller = Ctrl
    pk.keyboard = kbd
    sys.modules["pynput"] = pk
    sys.modules["pynput.keyboard"] = kbd

    from voice import inject as I, engine as E
    import numpy as np

    # --- 27 ---
    clipboard.update(val="原始", log=["原始"])
    inj = I.make_injector({"restore_clipboard": True, "paste_delay_ms": 20})
    inj("识别文字")
    time.sleep(0.45)
    assert clipboard["log"] == ["原始", "识别文字", "原始"], clipboard["log"]

    clipboard.update(val="原始", log=["原始"])
    inj("识别文字")
    time.sleep(0.08)
    pc_copy("刚刚复制")
    time.sleep(0.45)
    assert clipboard["log"] == ["原始", "识别文字", "刚刚复制"], clipboard["log"]
    print("[自检通过] 27 剪贴板未被新复制覆盖时才恢复，用户复制新内容后保留新内容")

    # --- 33 ---
    class FakeStream:
        def __init__(self):
            self.finished = False
            self.res = ""
            self.decoded_count = 0

        def accept_waveform(self, sr, a):
            pass

        def input_finished(self):
            self.finished = True

    class FakeOnlineRec:
        def create_stream(self):
            return FakeStream()

        def is_ready(self, st):
            return st.decoded_count < (2 if st.finished else 1)

        def decode_stream(self, st):
            st.decoded_count += 1
            if st.finished:
                st.res = "整段识别成功"

        def get_result(self, st):
            return st.res

    fake_R = types.ModuleType("voice.recognizer")
    fake_R.is_online = lambda arch: "online" in arch
    fake_R.create_online = lambda *a, **kw: FakeOnlineRec()
    fake_R.create_offline = lambda *a, **kw: None
    old_r_mod = sys.modules.get("voice.recognizer")
    sys.modules["voice.recognizer"] = fake_R

    class Ev(E.EngineEvents):
        def __init__(self):
            self.finals = []
            self.partials = []
            self.logs = []

        def on_final(self, t):
            self.finals.append(t)

        def on_partial(self, t):
            self.partials.append(t)

        def on_log(self, m):
            self.logs.append(m)

    try:
        ev = Ev()
        injected = []
        eng = E.VoiceEngine({"output_mode": "whole", "min_audio_sec": 0.1, "threads": 2},
                            Path(BASE) / "models", ev, injected.append)
        assert eng.load_model({"id": "m_online", "arch": "paraformer_online", "name": "ParaOnline"}), ev.logs
        audio = np.ones(16000, dtype="float32") * 0.2
        eng.start_worker()
        eng.busy = True
        eng.task_queue.put(audio)
        for _ in range(150):
            if injected and not eng.busy:
                break
            time.sleep(0.02)
        assert injected == ["整段识别成功"] and "识别器还没准备好" not in ev.logs, (injected, ev.logs)
        eng.shutdown()
        print("[自检通过] 33 流式模型 + 默认整段输出能通过队列输出文字")
    finally:
        if old_r_mod is not None:
            sys.modules["voice.recognizer"] = old_r_mod
        else:
            sys.modules.pop("voice.recognizer", None)

    # --- 34 ---
    class DelayedTailRec:
        def create_stream(self):
            return FakeStream()

        def is_ready(self, st):
            return st.decoded_count < (2 if st.finished else 1)

        def decode_stream(self, st):
            st.decoded_count += 1
            if st.finished and st.decoded_count == 2:
                time.sleep(0.15)
                st.res = "最后两个字"
            else:
                st.res = ""

        def get_result(self, st):
            return st.res

    ev34 = Ev()
    cursor = []
    eng34 = E.VoiceEngine({"output_mode": "stream", "stream_interval_ms": 5000},
                          Path(BASE) / "models", ev34, cursor.append)
    eng34.stream_recognizer = DelayedTailRec()
    eng34.stream_queue = queue.Queue(maxsize=200)
    t = threading.Thread(target=eng34._stream_loop, daemon=True)
    t.start()
    eng34.stream_queue.put(np.ones(1024, dtype="float32"))
    time.sleep(0.05)
    eng34.finish_stream()
    eng34.finish_stream()
    assert "".join(cursor) == "最后两个字" and ev34.partials[-1] == "最后两个字", (cursor, ev34.partials)
    print("[自检通过] 34 松键后补静音解码出的尾字完整上屏且重复 finish 不重复输出")

    # --- 35 ---
    cursor2 = list("今天下鱼")

    class MockInj:
        def __init__(self, buf):
            self.buf = buf

        def __call__(self, text):
            for ch in text:
                self.buf.append(ch)

        def backspace(self, n):
            for _ in range(n):
                if self.buf:
                    self.buf.pop()

    eng35 = E.VoiceEngine({"output_mode": "stream"}, Path(BASE) / "models", Ev(), MockInj(cursor2))
    eng35.stream_sent = "今天下鱼"
    eng35.stream_last = "今天下雨了"
    eng35.finish_stream()
    assert "".join(cursor2) == "今天下雨了", "".join(cursor2)

    cursor3 = list("今天下鱼")
    eng35b = E.VoiceEngine({"output_mode": "stream"}, Path(BASE) / "models",
                           Ev(), lambda t: cursor3.extend(list(t)))
    eng35b.stream_sent = "今天下鱼"
    with mock.patch.object(I, "press_backspace",
                           side_effect=lambda n: [cursor3.pop() for _ in range(n)]):
        eng35b._sync_stream_text("今天下雨了")
    assert "".join(cursor3) == "今天下雨了", "".join(cursor3)
    print("[自检通过] 35 流式纠正前文时先撤销旧字再上屏新结果，不会整句重复追加")

    # --- 52 ---
    p_src = open(os.path.join(BASE, "voice", "pages.py"), encoding="utf-8").read()
    tree = ast.parse(p_src)
    target_fn = None
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and any(
                        isinstance(n, ast.Constant) and "开始下载" in str(n.value)
                        for n in ast.walk(item)):
                    target_fn = item
    assert target_fn is not None, "未找到下载方法"
    ns = {
        "Path": Path, "threading": threading,
        "C": types.SimpleNamespace(MODELS_DIR=Path(BASE)),
        "R": types.SimpleNamespace(arch_spec=lambda a: {"label": "x"}),
        "catalog": types.SimpleNamespace(lang_label=lambda l: "zh"),
        "human_size": lambda n: str(n),
        "messagebox": types.SimpleNamespace(askokcancel=lambda *a, **k: True),
        "__file__": os.path.join(BASE, "voice", "pages.py"), "__builtins__": __builtins__,
    }
    exec(compile(ast.Module(body=[target_fn], type_ignores=[]), "pages_fn", "exec"), ns)
    fn = ns[target_fn.name]
    logs = []
    ui_q = []
    fake_self = types.SimpleNamespace(
        busy=False, rows={"m1": types.SimpleNamespace(config=lambda **k: None)},
        log=lambda m, lvl="info": logs.append((m, lvl)),
        _ui=lambda f: ui_q.append(f), _on_evt=lambda e: None,
        _done=lambda: None, app=types.SimpleNamespace(cfg={}),
    )
    fake_mod = types.SimpleNamespace(
        load_config=lambda: {},
        download_model=lambda *a, **k: (_ for _ in ()).throw(ValueError("sources.json 损坏")),
    )
    with mock.patch.object(_il, "import_module",
                           side_effect=lambda name: fake_mod if name == "模型下载" else None):
        fn(fake_self, {"id": "m1", "name": "M1", "files": [], "arch": "sense_voice", "langs": []})
        time.sleep(0.1)
    for f in list(ui_q):
        f()
    assert any("下载异常" in m and "sources.json" in m and lvl == "err" for m, lvl in logs), logs
    faulthandler.cancel_dump_traceback_later()
    print("[自检通过] 52 延迟执行的异常回调正常写出下载失败原因，无 NameError")


def selftest():
    # 先做语法编译检查
    for rel in ("voice/inject.py", "voice/engine.py", "voice/pages.py"):
        p = os.path.join(BASE, rel)
        compile(open(p, "rb").read(), p, "exec")
    r = subprocess.run([sys.executable, os.path.abspath(__file__), "--selftest-child"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
    if r.stdout:
        print(r.stdout.rstrip())
    if r.returncode != 0:
        raise RuntimeError("自检子进程失败（退出码 %s）：\n%s" % (r.returncode, r.stderr))


def main():
    if "--selftest-child" in sys.argv:
        _selftest_child()
        return 0
    apply_patches()
    selftest()
    print("\n全部修复与隔离自检已完成（未触碰真实剪贴板、键盘、麦克风或模型文件）。")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:  # noqa: BLE001
        print("\n修复或自检失败: %s" % e)
        sys.exit(1)
