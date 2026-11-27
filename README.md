# Voice Input Tool · 语音输入

> **Hold a key, speak, release — the text lands right at your cursor.**
> Everything runs locally. No network. Your microphone audio never leaves the machine.

![Python](https://img.shields.io/badge/Python-3.12-blue)
![Platform](https://img.shields.io/badge/Platform-Windows%2010%20%2F%2011-lightgrey)
![Offline](https://img.shields.io/badge/ASR-100%25%20Offline-brightgreen)
![License](https://img.shields.io/badge/License-MIT-green)

[中文](README.md) · **English**

---

## ⚠️ Read this first: this repository does NOT include the models

**The two models total roughly 470 MB, which exceeds GitHub's repository limits, so they are not committed.**

After cloning, you must download the models into the `models` directory before the program can recognize anything.

The two models do different jobs. Both come from the same official release page:

| Model | Purpose | Folder name after extraction (**must be exactly this**) | Size |
|---|---|---|---|
| SenseVoice-Small int8 | Whole-sentence output (default, higher accuracy) | `models\sensevoice` | 228 MB |
| Paraformer streaming, zh-en | Streaming output (text appears while you speak) | `models\paraformer-stream` | 227 MB |

### Official download links

From [k2-fsa/sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx/releases/tag/asr-models) (the official Next-gen Kaldi release page):

**① SenseVoice (whole-sentence mode, required)**

```
https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2
```

**② Paraformer streaming (streaming mode, optional)**

```
https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-streaming-paraformer-bilingual-zh-en.tar.bz2
```

> If you only want accuracy and don't need text appearing as you speak, **the first one is enough**.
> When the streaming model is missing, the program silently falls back to whole-sentence mode.

### How to download

**Option A: run the bundled script (recommended)**

```
下载模型.bat
```

The script downloads each file directly into the correct folder, then verifies the sizes and tells you whether the setup is usable.
It tries the `hf-mirror` mirror first and falls back to the official HuggingFace source automatically;
if the connection drops, just run it again — completed files are skipped and remaining ones resume. No manual extraction needed.

> The script's console output is in Chinese (it is encoded as GBK for the Chinese Windows console).

**Option B: download manually**

1. Open the links above and download the `.tar.bz2` archives
2. Extract them with 7-Zip or WinRAR (Windows' built-in extractor cannot open tar.bz2)
3. **Rename** the extracted folders and place them so the structure is exactly **this**:

```
语音输入工具\
└── models\
    ├── sensevoice\                    ← renamed from sherpa-onnx-sense-voice-...-2024-07-17
    │   ├── model.int8.onnx            228 MB
    │   └── tokens.txt                 308 KB
    └── paraformer-stream\             ← renamed from sherpa-onnx-streaming-paraformer-bilingual-zh-en
        ├── encoder.int8.onnx          158 MB
        ├── decoder.int8.onnx           68 MB
        └── tokens.txt                  74 KB
```

> A wrong folder name, or one extra nesting level (`models\sensevoice\sensevoice\...`), makes the program report
> "model files not found". The error dialog shows the exact path it looked at, so you can fix it from there.

---

## What problem does this solve

Typing into a chat box, an editor, or a browser search bar is much slower than speaking. Voice input methods are usually cloud-based, paid, or tied to one specific IME.

This tool's approach: **wherever your focus is, press the hotkey and speak — the text is pasted at the cursor when you finish.**

- 🔒 **Fully local**: recognition runs ONNX models on your CPU. No API key, no network requests, works offline
- 🎯 **App-agnostic**: WeChat, Feishu, VS Code, browsers, Word, Notepad… anything that accepts `Ctrl+V` works
- 🪶 **Lightweight**: a single `.py` file. Not packaged as an exe, no service installed, nothing written to the registry
- 🧠 **Two recognition modes**: whole-sentence for accuracy, streaming when you want to *see* the words appear
- 📝 **Hotwords**: automatically fix "配森" into "Python" so proper nouns stop needing manual corrections

---

## Quick start

### 1. Requirements

| Item | Requirement |
|---|---|
| OS | Windows 10 / 11 (uses Win32 APIs for caret position and the system tray) |
| Python | **3.12** (the script checks the version and relaunches itself with `py -3.12` if needed) |
| Microphone | Any; the system default input device is used |
| Disk | ~800 MB including models |

### 2. Install dependencies

```bat
py -3.12 -m pip install -r requirements.txt
```

If you are on a slow connection in China, use a mirror:

```bat
py -3.12 -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
```

### 3. Download the models

See [the section above](#-read-this-first-this-repository-does-not-include-the-models), or just double-click `下载模型.bat`.

### 4. Launch

```bat
py -3.12 语音输入.py
```

Or **double-click `语音输入.py`** — it switches itself to Python 3.12 automatically.

The settings window pops up on launch. Once you close it, the program minimizes to the system tray;
double-click the tray icon to bring it back.

> To avoid the black console window, launch it with `pythonw.exe` instead:
> ```bat
> pythonw.exe "full\path\to\语音输入.py"
> ```

---

## Usage

### Default behavior

1. Put the caret into any text field
2. **Hold `F9`** and speak
3. **Release** → the text is pasted at the caret

That's it.

### Two ways to trigger

Switch in the **Trigger** section of the settings window:

| Mode | How it works | Best for |
|---|---|---|
| **Hold to talk** (default) | Hold the key down, speak, release to insert | A sentence, a short message |
| **Click to talk** | Press once to start recording, press again to stop | Thinking while speaking, long dictation, when holding a key is awkward |

### Two output modes (important)

**These two modes use two completely different models — they are not two output styles of the same model.**

| | Whole-sentence (default) | Streaming |
|---|---|---|
| Model | SenseVoice-Small, 228 MB | Paraformer streaming, 227 MB |
| When text appears | All at once after you finish | While speaking, every N milliseconds |
| Chinese accuracy | High | **Noticeably lower** |
| Punctuation / number normalization | Yes ("九点" → "9点") | **No** |
| Hotwords | Fully applied | Applied per fragment; long words may fail |
| CPU usage | 0% while speaking, 2 cores pegged for 0.3 s afterwards | Low-to-moderate throughout, steady |

Actual difference on the same test clip:

| Mode | Result |
|---|---|
| Whole-sentence | 开饭时间早上9点至下午5点。 |
| Streaming | 菜放时间早上九点至下午五 |

The original sentence was "开放时间早上9点至下午5点" ("open from 9 am to 5 pm").

**Bottom line: use whole-sentence for accuracy, streaming for visibility.**
For everyday input, whole-sentence; for long dictation, streaming lets you watch the progress.

> The value of streaming is that **you can see the words moving as you speak**, so you immediately know
> whether anything is being captured. A forgotten hotkey, an unplugged microphone, or lost focus is spotted
> right away instead of after you have wasted a whole paragraph.

### Tray status dot

The small dot at the bottom-right of the tray icon shows the current state:

| Color | Meaning |
|---|---|
| 🟢 Green | Idle, ready to listen |
| 🔴 Red | Recording |
| 🟡 Yellow | Recognizing |
| ⚪ Grey | Paused / loading / error |

### Configurable hotkeys

The default is `F9`. In the settings window you can change it to:

`f4`–`f12`, `right_shift`, `right_ctrl`, `right_alt`, `caps_lock`, `scroll_lock`, `pause`, `insert`, or any single letter.

> Holding `caps_lock` toggles caps lock, so it is not recommended.
> `right_shift` suits the case where your left hand rests on the keyboard and your right hand is on the mouse.

---

## Hotwords: stop mishearing proper nouns

Click **Edit hotwords** in the settings window to open `config\热词.txt`, edit, save, and it applies on your next utterance.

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
开饭时间=开放时间
```

Whenever that exact mistake appears it is replaced, with no risk of touching unrelated text.

> Replacement happens **before** the text is inserted, so the first thing you see is already correct —
> no need to go back and fix the input box.
> A few dozen entries do not affect speed.
> **Hotwords are of limited use in streaming mode**; switch to whole-sentence output if you need them fully applied.

---

## Other settings

| Setting | Description |
|---|---|
| **CPU threads** | Default "Auto": starts with an estimate (usable in 2 s), then benchmarks the optimum in the background after 20 s and uses it on the next launch. You can also pick 1–N cores manually, or click **Start tuning** to actually benchmark every level |
| **Language** | "Auto (zh+en)" or "Chinese only" |
| **Recognize every XX ms** | Streaming mode only. Default 600, recommended 400–800. Smaller is smoother but more CPU-hungry |
| **On window close** | Minimize to tray and keep running / exit the program |
| **Sound cues** | One cue when recording starts and one when it ends; replace them with your own wav / mp3 |
| **Tray icon** | Replace with your own `.ico` (must be ico, not png) |
| **Restore defaults** | Restore the built-in sound cues and icon; the built-in resources are never deleted |

---

## FAQ

**Q: I press F9 and nothing happens.**
Check whether the tray dot is green. Grey means the model is still loading. If it stays grey, look for errors in `config\运行日志.txt`.

**Q: It says "model files not found" on launch.**
The models are not in the right place. Check against the [directory layout](#how-to-download); the folder names must be `sensevoice` and `paraformer-stream`.

**Q: Nothing gets typed in certain windows.**
1. That program runs as administrator → launch this program as administrator too
2. That program rejects simulated paste → pasting (`Ctrl+V`) is currently the only insertion method

**Q: I finished speaking but nothing was inserted, and the tray never turned red.**
Another application may have claimed the hotkey. Try a different key.

**Q: Recognition is inaccurate.**
1. Speak clearly and not too fast
2. Add your frequent terminology to the hotwords
3. Background noise reduces accuracy
4. The system default input device is used — if you plugged in a dedicated microphone, set it as default in Windows settings

**Q: Antivirus flags it.**
It is a plain Python script, not a packaged exe. If it gets blocked, whitelist the whole folder.

**Q: How do I start it automatically at login?**
Press `Win+R`, enter `shell:startup`, and drop a shortcut there. Set the target to `pythonw.exe "full\path\to\语音输入.py"` to avoid the console window.

**Q: How do I migrate to another machine?**
Copy the `config` folder and the models. `config` holds your settings, hotwords, sound cues, and icon.

---

## Project layout

```
语音输入工具\
├── 语音输入.py                  Main program — the only thing you need to run
├── 下载模型.bat                 One-click model download
├── requirements.txt             Python dependencies
├── README.md                    Chinese README
├── README.en.md                 This file
├── 说明.md                      Detailed Chinese manual
├── config\                      Everything configurable (created on first run)
│   ├── config.json              Your settings; delete it to restore defaults
│   ├── 热词.txt                 Hotword list
│   ├── icon.ico                 Tray icon, replaceable
│   ├── 运行日志.txt             Run log — check this when something breaks
│   └── audio\
│       ├── press.wav            Cue played on key press
│       └── release.wav          Cue played on key release
└── models\                      ← you must download these; not in the repo
    ├── sensevoice\
    └── paraformer-stream\
```

---

## Tech stack

| Component | Role |
|---|---|
| [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) | Offline speech recognition inference engine (Next-gen Kaldi) |
| [SenseVoice](https://github.com/FunAudioLLM/SenseVoice) | Alibaba FunAudioLLM's high-accuracy multilingual ASR model |
| [Paraformer](https://www.modelscope.cn/models/damo/speech_paraformer_asr_nat-zh-cn-16k-common-vocab8404-online/summary) | DAMO Academy's streaming ASR model |
| sounddevice / PortAudio | Microphone capture |
| pynput | Global hotkey listening and simulated key presses |
| pyperclip | Clipboard read/write |
| pystray + Pillow | System tray and icon rendering |
| tkinter | Settings UI (bundled with Python) |

## Performance (measured on an i5-4590)

| Item | Value |
|---|---|
| Launch to ready | 2.3 s |
| Whole-sentence, 5.6 s of audio | 0.22 s (2 threads) |
| Whole-sentence, 10 s utterance | ~0.4 s |
| Streaming model first load | 2.2 s |
| Streaming output latency | 600 ms (adjustable) |
| Memory (whole-sentence mode) | ~500 MB |
| Memory (both models loaded) | ~1 GB |
| Idle CPU | 0 % |

---

## Notes

The models come from k2-fsa/sherpa-onnx and Alibaba FunAudioLLM respectively and are governed by their own model licenses; refer to the official repositories for specifics.
This repository contains only the program code written for this project, released under the [MIT License](LICENSE).

For the in-depth manual (every setting, the tuning logic, measured comparisons), see [说明.md](说明.md) (Chinese).
