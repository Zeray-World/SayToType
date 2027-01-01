#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
语音输入引擎 —— 从原 VoiceInputApp 里抽出的「非界面」部分。

为什么拆出来：
  原来的 VoiceInputApp 把 Tk 窗口、托盘、热键、音频流、识别器全揉在一个类里，
  想换模型就得动 GUI，想改 GUI 就得担心碰坏录音。拆完之后：
    engine.py  只管 录音 → 识别 → 上屏
    ui_tab.py  只管画界面、读控件、调 engine
    main.py    只管装配和启动

兼容性：engine 不 import tkinter，只通过 on_state / on_text 回调通知界面，
所以它能在没有 GUI 的环境里被单独测试（自检脚本就是这么做的）。
"""

from __future__ import annotations

import os
import queue
import threading
import time
import traceback
from pathlib import Path

import numpy as np

SAMPLE_RATE = 16000


class EngineEvents:
    """界面需要实现（或忽略）的回调集合。默认实现全是空操作。"""

    def on_state(self, state: str):
        """state: loading / idle / rec / think / error"""

    def on_log(self, msg: str):
        pass

    def on_partial(self, text: str):
        """流式模式的中间结果"""

    def on_final(self, text: str):
        """最终文本，界面可回显"""

    def on_error(self, msg: str):
        pass


class VoiceEngine:
    """
    录音 + 识别 + 上屏。与界面解耦。
    线程模型：
      主线程      —— 调用 begin/end（由热键或 UI 触发）
      音频回调线程 —— PortAudio，只往缓冲里塞数据
      解码线程    —— 消费队列，跑识别
    """

    def __init__(self, cfg, models_root, events=None, injector=None):
        self.cfg = cfg
        self.models_root = Path(models_root)
        self.ev = events or EngineEvents()
        self.injector = injector            # (text) -> None，负责粘贴到光标处

        self.recording = False
        self.enabled = True
        self.loading = True
        self.busy = False
        self.frames = []
        self.audio_stream = None
        self.audio_lock = threading.RLock()
        self.audio_gen = 0
        self.audio_last_frame = 0.0
        self.audio_frame_count = 0
        self.audio_status = ""
        self.audio_status_logged = False
        self.stream_opened_at = 0.0
        self.rec_start = 0.0
        self.shutting_down = False

        # 当前模型
        self.model = None                   # models.json 里的一条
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
        self._stream_finish_lock = threading.Lock()

        self.task_queue = queue.Queue()
        self.worker = None
        self.threads_used = 0

        ms = float((cfg or {}).get("max_record_sec", 120) or 120)
        blocks = max(1, int(SAMPLE_RATE / 1024))
        self._max_frames = int(ms * blocks)
        self._frames_capped_logged = False

    # ══════════════════════════════════════════════════
    #  模型
    # ══════════════════════════════════════════════════
    def resolve_threads(self):
        from . import bench
        v = self.cfg.get("threads", "auto")
        if isinstance(v, bool):
            return 2
        if isinstance(v, int):
            return max(1, min(v, os.cpu_count() or 4))
        if isinstance(v, str) and v.isdigit():
            return max(1, min(int(v), os.cpu_count() or 4))
        return bench.auto_threads(self.cfg, self.ev.on_log)

    def load_model(self, model: dict | None = None, blocking=False):
        """
        加载（或切换）模型。model 为 None 时用配置里记录的当前模型。
        整段模型和流式模型分开缓存：切输出模式不用重新加载。
        """
        from . import recognizer as R
        model = model or self.model
        if not model:
            self.ev.on_error("没有选择模型")
            return False
        try:
            t0 = time.time()
            threads = self.resolve_threads()
            mode = self.cfg.get("output_mode", "whole")
            want_arch = model.get("arch", "")
            online = R.is_online(want_arch)

            if online:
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
                if self.recognizer is not None and self.loaded_model_id == model["id"]:
                    self.threads_used = threads
                    self.loading = False
                    self.ev.on_state("idle")
                    return True
                self.recognizer = R.create_offline(
                    self.models_root, model, threads,
                    self.cfg.get("language", "auto"))

            self.model = model
            self.loaded_model_id = model["id"]
            self.threads_used = threads
            self.loading = False
            self.ev.on_state("idle")
            self.ev.on_log("模型加载完成：%s（%d 线程，%.2f 秒）"
                           % (model.get("name"), threads, time.time() - t0))
            return True
        except Exception as e:
            self.loading = False
            self.ev.on_state("error")
            self.ev.on_log("模型加载失败：%s" % e)
            self.ev.on_error(str(e))
            return False

    # ══════════════════════════════════════════════════
    #  音频流
    # ══════════════════════════════════════════════════
    def _mic_device(self):
        from . import config as C
        return C.cfg_mic_device(self.cfg)

    def start_audio_stream(self):
        with self.audio_lock:
            return self._start_locked()

    def _start_locked(self):
        import sounddevice as sd
        self._close_locked()
        self.audio_gen += 1
        gen = self.audio_gen

        def callback(indata, frames, time_info, status):
            # 旧流的残留回调必须挡住，否则音频会重复、时长翻倍
            if gen != self.audio_gen:
                return
            if status:
                self.audio_status = str(status)
                if not self.audio_status_logged:
                    self.audio_status_logged = True
                    self.ev.on_log("音频流告警：%s" % status)
            self.audio_last_frame = time.time()
            if not self.recording:
                return
            self.audio_frame_count += 1
            if len(self.frames) < self._max_frames:
                self.frames.append(indata.copy())
            elif not self._frames_capped_logged:
                self._frames_capped_logged = True
                self.ev.on_log("录音超过 %.0f 秒上限，后续音频被丢弃"
                               % float(self.cfg.get("max_record_sec", 120)))
            if self.stream_queue is not None:
                try:
                    self.stream_queue.put_nowait(indata[:, 0].copy())
                except queue.Full:
                    try:
                        self.stream_queue.get_nowait()
                    except Exception:
                        pass
                    try:
                        self.stream_queue.put_nowait(indata[:, 0].copy())
                    except Exception:
                        pass
                except Exception:
                    pass

        st = None
        dev_idx = self._mic_device()
        try:
            st = sd.InputStream(
                samplerate=SAMPLE_RATE, channels=1, dtype="float32",
                blocksize=1024, callback=callback,
                device=dev_idx,
            )
            st.start()
            self.audio_stream = st
            self.stream_opened_at = time.time()
            self.audio_last_frame = time.time()
            self.audio_status = ""
            self.audio_status_logged = False
            # 日志必须写「实际打开的那个设备」。
            # 以前这里查的是 query_devices(kind="input")（= 系统默认设备），
            # 用户指定了别的麦克风时日志会显示成另一个名字，
            # 排查「能录音但全是静音」时会被这条日志带到错误方向。
            try:
                if dev_idx is None:
                    name = "%s（系统默认）" % sd.query_devices(kind="input")["name"]
                else:
                    name = sd.query_devices(dev_idx)["name"]
            except Exception:
                name = "未知设备"
            self.ev.on_log("麦克风已打开：%s（流#%d）" % (name, gen))
            return True
        except Exception as e:
            if st is not None:
                try:
                    st.close()
                except Exception:
                    pass
            self.audio_stream = None
            self.ev.on_log("麦克风打开失败：%s" % e)
            return False

    def _close_locked(self):
        st, self.audio_stream = self.audio_stream, None
        if st is None:
            return
        for fn in (st.stop, st.close):
            try:
                fn()
            except Exception:
                pass

    def close_audio_stream(self):
        with self.audio_lock:
            self._close_locked()

    def audio_stream_alive(self):
        with self.audio_lock:
            st = self.audio_stream
        if st is None:
            return False
        try:
            return bool(st.active)
        except Exception:
            return False

    def ensure_audio_stream(self, force=False):
        with self.audio_lock:
            if not force and self._alive_locked():
                return True
            if force:
                self.ev.on_log("音频流长时间无数据，强制重开（状态：%s）"
                               % (self.audio_status or "静默停摆"))
            else:
                self.ev.on_log("音频流已失效，正在自动重开（上次原因：%s）"
                               % (self.audio_status or "未知"))
            ok = self._start_locked()
            if ok and self._alive_locked():
                return True
            self.ev.on_log("音频流重开失败，本次录音大概率没有声音")
            return False

    def _alive_locked(self):
        st = self.audio_stream
        if st is None:
            return False
        try:
            return bool(st.active)
        except Exception:
            return False

    # ══════════════════════════════════════════════════
    #  录音
    # ══════════════════════════════════════════════════
    def begin_record(self):
        if self.recording:
            return
        if self.loading or self.busy or not self.enabled:
            self.ev.on_log("热键已按下，但当前不能录音（loading=%s busy=%s enabled=%s）"
                           % (self.loading, self.busy, self.enabled))
            return
        alive = self.audio_stream_alive()
        if not alive:
            self.ensure_audio_stream()
        self.frames = []
        self.audio_frame_count = 0
        self._frames_capped_logged = False
        self.rec_start = time.time()
        self.recording = True
        self.ev.on_state("rec")
        self.ev.on_log("开始录音（音频流%s）" % ("正常" if alive else "已重开"))
        try:
            from . import audio
            audio.play_sound("press", self.cfg)
        except Exception:
            pass
        if self._mode_is_stream():
            self._begin_stream()

    def end_record(self, duration=0.0):
        was_recording = self.recording
        self.recording = False
        if was_recording:
            try:
                from . import audio
                audio.play_sound("release", self.cfg)
            except Exception:
                pass
        if not self.frames:
            self.ev.on_log("录音结束，但没有收到音频（%.2f 秒，流%s，状态：%s）"
                           % (duration,
                              "在线" if self.audio_stream_alive() else "离线",
                              self.audio_status or "无告警"))
            # 流式会话也要收尾，否则 _stream_loop 会一直空转
            if self.stream_queue is not None:
                self.finish_stream()
            self.ev.on_state("idle")
            self.ensure_audio_stream()
            return
        audio = np.concatenate(self.frames, axis=0).flatten()
        self.frames = []
        real = len(audio) / SAMPLE_RATE
        if real < float(self.cfg.get("min_audio_sec", 0.35)):
            self.ev.on_log("录音太短（%.2f 秒），忽略" % real)
            if self.stream_queue is not None:
                self.finish_stream()
            self.ev.on_state("idle")
            return
        peak = float(np.max(np.abs(audio))) if audio.size else 0.0
        if peak < 0.006:
            self.ev.on_log("音量过低（峰值 %.4f），忽略" % peak)
            if self.stream_queue is not None:
                self.finish_stream()
            self.ev.on_state("idle")
            return
        self.busy = True
        self.ev.on_state("think")
        # 流式会话：先同步收尾流式解码线程并吐出剩余尾字，不再把整段音频重复投给离线队列
        if self.stream_queue is not None:
            try:
                self.finish_stream()
            finally:
                self.busy = False
                self.ev.on_state("idle")
            return
        self.task_queue.put(audio)

    def _mode_is_stream(self):
        return self.cfg.get("output_mode", "whole") == "stream"

    # ══════════════════════════════════════════════════
    #  识别
    # ══════════════════════════════════════════════════
    def start_worker(self):
        # 停止引擎后重新启动会复用同一实例：复位退出标志并重建队列，
        # 避免旧 shutdown 留下的 None 哨兵或 shutting_down=True 让新线程直接退出。
        self.shutting_down = False
        self.task_queue = queue.Queue()
        self.busy = False

        def loop():
            # 用哨兵 + shutting_down 双条件退出：
            # 原来的 while True 在 shutdown 之后仍阻塞在 get() 上，
            # 线程永远退不出去。走一次 quit 就少一个线程。
            while not self.shutting_down:
                try:
                    audio = self.task_queue.get(timeout=0.5)
                except queue.Empty:
                    continue
                if audio is None:
                    break
                try:
                    self._handle(audio)
                except Exception:
                    self.ev.on_log("识别线程异常：%s" % traceback.format_exc())
                finally:
                    self.busy = False
                    self.ev.on_state("idle")
        self.worker = threading.Thread(target=loop, daemon=True)
        self.worker.start()

    def _handle(self, audio):
        # 流式模型配“整段输出”：只有 stream_recognizer，用流式识别器整段解码补尾字，
        # 不能因为 self.recognizer 为空就丢弃整段录音。
        if self.stream_recognizer is not None and (
                self.loaded_online or self.recognizer is None):
            self._handle_online_whole(audio)
            return
        if self.recognizer is None:
            self.ev.on_log("识别器还没准备好")
            return
        t0 = time.time()
        st = self.recognizer.create_stream()
        st.accept_waveform(SAMPLE_RATE, audio)
        self.recognizer.decode_stream(st)
        text = (st.result.text or "").strip()
        self.ev.on_log("识别 %.2f 秒音频，用时 %.2f 秒：%s"
                       % (len(audio) / SAMPLE_RATE, time.time() - t0, text))
        if not text:
            return
        text = self.apply_hotwords(text)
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

    def apply_hotwords(self, text):
        try:
            from . import hotwords
            return hotwords.apply(text, self.cfg)
        except Exception:
            return text

    # ══════════════════════════════════════════════════
    #  流式
    # ══════════════════════════════════════════════════
    def _begin_stream(self):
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
                stream.accept_waveform(SAMPLE_RATE, chunk)
                while rec.is_ready(stream):
                    rec.decode_stream(stream)
                    txt = rec.get_result(stream)
                    if txt and txt != self.stream_last:
                        self.stream_last = txt
                        self.ev.on_partial(txt)
            # 收尾：录音停了之后，模型内部还有一段没被 is_ready 放行的
            # 尾音（流式模型要等右侧上下文够了才出字）。不补这段静音、
            # 不强制 input_finished，用户说的最后几个字会永远丢掉。
            try:
                stream.accept_waveform(SAMPLE_RATE, np.zeros(
                    int(SAMPLE_RATE * 0.5), dtype="float32"))
                stream.input_finished()
                while rec.is_ready(stream):
                    rec.decode_stream(stream)
                final = rec.get_result(stream)
                if final and final != self.stream_last:
                    self.stream_last = final
                    self.ev.on_partial(final)
            except Exception:
                pass
        except Exception:
            self.ev.on_log("流式识别异常：%s" % traceback.format_exc())

    def _sync_stream_text(self, cur):
        """把光标处已上屏的 stream_sent 同步到最新 cur。

        正常延长只补差异；模型纠正前文时先 Backspace 撤掉光标后错误片段，再输入新差异。
        注意在 stream_lock 外做键盘/粘贴，避免长延时阻塞其它读状态的线程。
        """
        cur = self.apply_hotwords(cur)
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
            self.stream_obj = None

    # ══════════════════════════════════════════════════
    #  生命周期
    # ══════════════════════════════════════════════════
    def shutdown(self):
        self.shutting_down = True
        self.stream_stop = True
        try:
            self.stream_stop_event.set()
        except Exception:
            pass
        self.close_audio_stream()
        # 唤醒阻塞在 get() 上的工作线程，让它看到 shutting_down 后退出。
        # 只置标志不够：队列空时 get() 会一直等下去。
        try:
            self.task_queue.put_nowait(None)
        except Exception:
            pass
        w = self.worker
        if w is not None and w.is_alive():
            try:
                w.join(timeout=2.0)
            except Exception:
                pass
        self.worker = None
