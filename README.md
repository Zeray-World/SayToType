# Voice Input Tool · 语音输入

> **Hold a key, speak, release — the text lands right at your cursor.**
> Everything runs locally. No network. Your microphone audio never leaves the machine.

![Python](https://img.shields.io/badge/Python-3.12-blue)
![Platform](https://img.shields.io/badge/Platform-Windows%2010%20%2F%2011-lightgrey)
![Offline](https://img.shields.io/badge/ASR-100%25%20Offline-brightgreen)
![Models](https://img.shields.io/badge/Built--in%20catalog-25%20models-orange)
![License](https://img.shields.io/badge/License-MIT-green)

[中文](README.md) · **English**

**What's new in v2.0**: a real GUI with a built-in **Model Manager** — 25 offline ASR models
(SenseVoice, Paraformer, Zipformer, Whisper, NeMo Parakeet, Moonshine, FireRedASR and more)
browsable, downloadable and switchable in-app, with resume-on-interrupt and an HF mirror for
China. Plus microphone device selection, a graphical hotword editor, a thread benchmark
dialog and many more settings. See [CHANGELOG.md](CHANGELOG.md).

---

## ⚠️ Read this first: this repository does NOT include the models

**Models range from 24 MB to 1.7 GB each, so none of them are committed.**

After cloning, you must download at least one model before the program can recognize anything.
**You no longer need scripts or manual extraction** — the app ships with a full model catalog
and downloads straight into the right place.

### Recommended models

| Use case | Model | Size | Languages |
|---|---|---|---|
| **Chinese accuracy (default pick)** | SenseVoice Small | 228 MB | zh · en · ja · ko · yue |
| **Streaming (text while you speak)** | Paraformer streaming | 226 MB | zh · en |
| Tiny & fast | Streaming Zipformer 14M | 24 MB | zh |
| English only | NeMo Parakeet v2 | 631 MB | en |
| Whisper experience | Whisper Large v3 | 1.7 GB | 99 languages |

The full catalog lives in [`模型管理器/数据/models.json`](模型管理器/数据/models.json) —
**25 models across 20+ architectures**, grouped into three tabs: whole-sentence (整段识别),
streaming (流式识别), and special / multilingual (专项·多语种). Each entry carries
quality / speed / balance scores with sources, so you can pick with data instead of guessing.

### How to download

**Option A: from the app (recommended)**

1. Launch the app (see [Quick start](#quick-start))
2. On the **Home** page, pick a tab, sort by *quality* / *speed* / *balanced*
3. Click **下载** on any model — files go straight into `models\`, interrupted downloads resume

**Option B: command line**

```bat
py -3.12 语音输入.pyw --list          # list the whole catalog and its state
模型管理器\模型下载.py download sensevoice-small    # download one model
模型管理器\模型下载.py download all                 # download everything enabled
模型管理器\模型下载.py verify                       # verify integrity of downloaded files
```

Downloads try the **HF-Mirror** mirror and the **official HuggingFace** source; run
`模型管理器\模型下载.py test` to measure both and pick the faster one. Nothing is hardcoded —
sources are data in [`sources.json`](模型管理器/数据/sources.json), add your own mirror by
adding an entry.

> Models come from the official [k2-fsa/sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)
> releases and related upstream repos. The downloader verifies file sizes and never
> half-installs a model silently.

---

## What problem does this solve

Typing into a chat box, an editor, or a browser search bar is much slower than speaking.
Voice input methods are usually cloud-based, paid, or tied to one specific IME.

This tool's approach: **wherever your focus is, press the hotkey and speak — the text is pasted at the cursor when you finish.**

- 🔒 **Fully local**: recognition runs ONNX models on your CPU. No API key, no network requests, works offline
- 🎛️ **Real GUI**: a two-page main window — *Home* for model management, *Voice Input* for daily use — plus tray and hotkey, everything configurable in-app
- 🧠 **25 models, not 2**: switch between SenseVoice, Paraformer, Whisper, Zipformer, Parakeet… the recognizer dispatches by architecture, adding a model means editing JSON, not code
- 🎯 **App-agnostic**: WeChat, Feishu, VS Code, browsers, Word, Notepad… anything that accepts `Ctrl+V` works
- 🪶 **Lightweight**: pure Python, not packaged as an exe, no service installed, nothing written to the registry
- 📝 **Hotwords**: automatically fix "配森" into "Python" so proper nouns stop needing manual corrections

---

## Quick start

### 1. Requirements

| Item | Requirement |
|---|---|
| OS | Windows 10 / 11 (uses Win32 APIs for caret position and the system tray) |
| Python | **3.12** |
| Microphone | Any; default input device, or pick a specific one in Settings |
| Disk | 100 MB program + whatever models you download (24 MB – 1.7 GB each) |

### 2. Install dependencies

```bat
py -3.12 -m pip install -r requirements.txt
```

If you are on a slow connection in China, use a mirror:

```bat
py -3.12 -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
```

### 3. Download a model

Launch the app and download from the **Home** page, or use the command line — see
[the section above](#-read-this-first-this-repository-does-not-include-the-models).

### 4. Launch

**Double-click `语音输入.pyw`** — that's it, no console window (`.pyw` runs windowless by design).

Or from a terminal:

```bat
py -3.12 语音输入.pyw              # normal launch
py -3.12 语音输入.pyw --check      # environment self-check only, no window
py -3.12 语音输入.pyw --list       # print the model catalog and states
```

### 5. First run — three clicks

1. On the **Voice Input** page click **选择模型…** — only fully downloaded models are listed; pick one
2. Click **启动引擎** and wait for the status to turn 待命 (ready)
3. Hold the hotkey and speak

---

## Usage

### The main window

Left-side navigation, two pages:

| Page | What it does |
|---|---|
| **主页 · 模型管理** | Stats bar (ready / missing / disk usage / total), three category tabs, four sort modes, one-click download with resume, live run log |
| **语音输入** | Current state, model selection, engine start/stop, output mode, recognition results, log |

Closing the window minimizes to the tray (configurable). The tray menu has
**打开主界面 / 暂停·启用 / 退出**.

### Default behavior

1. Put the caret into any text field
2. **Hold `F9`** and speak
3. **Release** → the text is pasted at the caret

That's it.

### Two ways to trigger

Switch in **Settings → 热键与触发**:

| Mode | How it works | Best for |
|---|---|---|
| **Hold to talk** (default) | Hold the key down, speak, release to insert | A sentence, a short message |
| **Click to talk** | Press once to start recording, press again to stop | Thinking while speaking, long dictation |

### Two output modes (important)

**These are not two styles of one model — they need different model types.** On the Voice Input
page, the *streaming* option is automatically greyed out unless the selected model is a
streaming (online) architecture.

| | Whole-sentence (default) | Streaming |
|---|---|---|
| Model type | Offline (SenseVoice, Paraformer, Whisper…) | Online (Paraformer streaming, Zipformer streaming…) |
| When text appears | All at once after you finish | While speaking, every N ms |
| Chinese accuracy | High | **Noticeably lower** |
| Punctuation / number normalization | Yes ("九点" → "9点") | **No** |
| Hotwords | Fully applied | Applied per fragment; long words may fail |
| CPU usage | 0% while speaking, burst afterwards | Low-to-moderate throughout |

**Bottom line: use whole-sentence for accuracy, streaming for visibility.**

### Tray status dot

The small dot at the bottom-right of the tray icon shows the current state:

| Color | Meaning |
|---|---|
| 🟢 Green | Idle, ready to listen |
| 🔴 Red | Recording |
| 🟡 Yellow | Recognizing |
| ⚪ Grey | Paused / loading / error |

### Configurable hotkeys

Default is `F9`. In Settings the hotkey is a free-text field: **any key from F1–F24**,
`space`, `tab`, `caps_lock`, `insert`, `pause`, `scroll_lock`, or **any single letter/digit**.

The hotkey layer has self-healing: if a key-release event is ever missed (hook recycled,
focus switched to an admin window), any subsequent release resets the state, and a stuck
hold is force-recovered by timeout — no more restart-to-fix-a-dead-hotkey.

---

## Settings — everything is in-app now

Open with **打开设置** on the Voice Input page.

| Group | Settings |
|---|---|
| **热键与触发** | Hotkey (free text), trigger mode: hold / click |
| **麦克风** | Input device dropdown — **new in v2.0**. Previously fixed to the system default, which broke on virtual sound cards (VB-CABLE, RDP mic); now you can pick the real device |
| **识别** | Language (`auto` / `zh` / `en` / `ja` / `ko` / `yue`), CPU threads (`auto` / 1 / 2 / 4 / 8) with a **benchmark dialog** that times every level on your machine and applies the recommendation |
| **行为** | Sound cues, restore clipboard after paste, enable hotwords, minimize-to-tray on close |
| **更多** | Hotword editor, sound & icon replacement |

### Hotwords: stop mishearing proper nouns

Click **编辑热词…** to open the graphical editor (new in v2.0): rows of 原词 → 替换为,
each row with an enable checkbox, plus 全部生效 / 全部失效 batch toggles.

**Style 1: just write the word (fuzzy, pinyin-based matching)**

```
Claude
王晓明
飞书
```

Saying "王小名" produces "王晓明"; saying "pyton" produces "Python".

**Style 2: write `wrong=right` (exact replacement, most reliable)**

```
配森=Python
杰森=JSON
克劳德=Claude
```

> Replacement happens **before** the text is inserted, so the first thing you see is already correct.
> Hotwords are of limited use in streaming mode; switch to whole-sentence output if you need them fully applied.

### Sounds & tray icon

Click **提示音与图标…** to replace the press/release cue sounds (wav / mp3, with preview)
and the tray icon (`.ico`), or restore the built-in ones. If `config\icon.ico` is missing,
the app generates one so the tray is never empty.

---

## FAQ

**Q: I press F9 and nothing happens.**
Check the tray dot. Grey = model still loading or paused (tray menu → 暂停·启用). If it stays grey, look at `config\运行日志.txt`.

**Q: The model I want isn't in the picker.**
The picker only lists **fully downloaded** models. Download it on the Home page first.

**Q: Nothing gets typed in certain windows.**
1. That program runs as administrator → launch this program as administrator too
2. That program rejects simulated paste → pasting (`Ctrl+V`) is currently the only insertion method

**Q: Recognition is inaccurate.**
1. Speak clearly and not too fast
2. Add your frequent terminology to the hotwords
3. Background noise reduces accuracy
4. Pick the right microphone in Settings → 麦克风 (don't let it land on a virtual device)
5. Try a different model — sort the catalog by 质量 (quality) and grab a bigger one

**Q: A download failed halfway.**
Just click download again — `.part` temp files are kept and the download resumes from where it stopped.

**Q: Antivirus flags it.**
It is plain Python source, not a packaged exe. If it gets blocked, whitelist the whole folder.

**Q: How do I start it automatically at login?**
Press `Win+R`, enter `shell:startup`, and drop a shortcut to `语音输入.pyw` there. Then tick **启动时自动启动** on the Voice Input page so the engine loads without clicks.

**Q: How do I migrate to another machine?**
Copy the whole folder plus your downloaded `models` directory. `config` holds your settings, hotwords, sounds and icon; the config dir is portable and falls back to the user profile if not writable.

**Q: Something feels broken — is it me or the code?**
Run `py -3.12 语音输入.pyw --check`. It verifies Python version, every dependency, the model catalog, all 25 architecture mappings and each model's file state, and prints exactly what's wrong.

---

## Project layout

```
SayToType/
├── 语音输入.pyw                 Entry point — double-click to launch the GUI
│                                 (also: --check self-test, --list model catalog)
├── voice/                       The application package
│   ├── main_window.py           Main window: navigation + page assembly + tray/hotkey wiring
│   ├── pages.py                 Home page (model manager) + Voice Input page + settings dialog
│   ├── settings_ui.py           Hotword editor / thread benchmark / sound & icon dialogs
│   ├── widgets.py               Shared card / pill / button widgets
│   ├── engine.py                Recording → recognition → paste, decoupled from the GUI
│   ├── recognizer.py            Factory: dispatches 25 models / 20+ architectures to sherpa-onnx
│   ├── catalog.py               Model catalog: state detection, sorting, scoring
│   ├── audio.py                 Sound cues, icon generation, device helpers
│   ├── tray_hotkey.py           System tray + global hotkey with self-healing
│   ├── hotwords.py              Hotword matching & replacement
│   ├── inject.py                Caret locating and simulated paste
│   ├── bench.py                 Thread-count benchmarking
│   └── config.py                Paths, config load/save, logging (with rotation)
├── 模型管理器/                   Model Manager
│   ├── 模型下载.py               Download kernel (CLI + library used by the GUI)
│   └── 数据/
│       ├── models.json          The 25-model catalog (data, not code)
│       └── sources.json         Download sources (HuggingFace / mirror), add your own
├── requirements.txt             Python dependencies
├── README.md                    Documentation (English)
├── CHANGELOG.md                 Version history
├── LICENSE                      MIT
├── config/                      Everything configurable (created on first run)
│   ├── config.json              Your settings; delete it to restore defaults
│   ├── 热词.txt                 Hotword list
│   ├── icon.ico                 Tray icon, replaceable
│   ├── 运行日志.txt             Run log, rotated at 2 MB (keeps 3 old files)
│   └── audio/
│       ├── press.wav            Cue played on key press
│       └── release.wav          Cue played on key release
└── models/                      ← downloaded models live here; not in the repo
```

---

## Tech stack

| Component | Role |
|---|---|
| [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) | Offline speech recognition inference engine (Next-gen Kaldi) |
| [SenseVoice](https://github.com/FunAudioLLM/SenseVoice) | Alibaba FunAudioLLM's high-accuracy multilingual ASR model |
| [Paraformer](https://www.modelscope.cn/models/damo/speech_paraformer_asr_nat-zh-cn-16k-common-vocab8404-online/summary) | DAMO Academy's streaming ASR model |
| [Whisper](https://github.com/openai/whisper) et al. | The wider catalog (Zipformer, Parakeet, Moonshine, FireRedASR…) via sherpa-onnx |
| sounddevice / PortAudio | Microphone capture |
| pynput | Global hotkey listening and simulated key presses |
| pyperclip | Clipboard read/write |
| pystray + Pillow | System tray and icon rendering |
| pypinyin | Pinyin matching for fuzzy hotwords |
| tkinter | GUI (bundled with Python) |

## Performance (measured on an i5-4590)

| Item | Value |
|---|---|
| Launch to window | ~2 s |
| Whole-sentence, 5.6 s of audio | 0.22 s (2 threads, SenseVoice) |
| Streaming output latency | 600 ms (adjustable) |
| Memory (one offline model) | ~500 MB |
| Idle CPU | 0 % |

---

## Notes

The models come from k2-fsa/sherpa-onnx and their respective upstream authors and are governed by their own model licenses; refer to the official repositories for specifics.
This repository contains only the program code written for this project, released under the [MIT License](LICENSE).
