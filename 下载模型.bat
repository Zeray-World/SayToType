@echo off
chcp 936 >nul
setlocal enabledelayedexpansion
cd /d "%~dp0"

echo ==================================================
echo    语音输入工具 - 模型一键下载
echo ==================================================
echo.
echo 本脚本会把两个识别模型下载到 models 目录。
echo 合计约 470 MB，请保持网络通畅。
echo.
echo   [1] SenseVoice 整段识别模型  （必需，228 MB）
echo   [2] Paraformer 流式识别模型  （可选，227 MB）
echo.
echo 优先走 hf-mirror 国内镜像，失败自动切 HuggingFace 官方源。
echo.

set "SV_DIR=models\sensevoice"
set "PF_DIR=models\paraformer-stream"

if not exist "%SV_DIR%" mkdir "%SV_DIR%"
if not exist "%PF_DIR%" mkdir "%PF_DIR%"

rem ---------- 环境检查 ----------
where curl >nul 2>nul
if errorlevel 1 (
    echo [错误] 没有找到 curl.exe，无法下载。
    echo        请使用 Windows 10 1803 及以上版本，
    echo        或按 README.md 里的链接手动下载模型。
    goto :fail
)

set "HF1=https://hf-mirror.com"
set "HF2=https://huggingface.co"
set "FAILED=0"

rem ---------- 必需：SenseVoice ----------
echo [1/2] 下载 SenseVoice 整段识别模型……
call :get "%SV_DIR%\model.int8.onnx" "csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/resolve/main/model.int8.onnx" 200000000 "SenseVoice 模型主体"
call :get "%SV_DIR%\tokens.txt" "csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/resolve/main/tokens.txt" 200000 "SenseVoice 词表"

rem ---------- 可选：Paraformer 流式 ----------
echo.
echo [2/2] 下载 Paraformer 流式识别模型……
call :get "%PF_DIR%\encoder.int8.onnx" "csukuangfj/sherpa-onnx-streaming-paraformer-bilingual-zh-en/resolve/main/encoder.int8.onnx" 140000000 "流式模型 encoder"
call :get "%PF_DIR%\decoder.int8.onnx" "csukuangfj/sherpa-onnx-streaming-paraformer-bilingual-zh-en/resolve/main/decoder.int8.onnx" 60000000 "流式模型 decoder"
call :get "%PF_DIR%\tokens.txt" "csukuangfj/sherpa-onnx-streaming-paraformer-bilingual-zh-en/resolve/main/tokens.txt" 40000 "流式模型词表"

rem ---------- 校验 ----------
echo.
echo ==================================================
echo    校验结果
echo ==================================================
call :check "%SV_DIR%\model.int8.onnx" "SenseVoice model.int8.onnx"
call :check "%SV_DIR%\tokens.txt" "SenseVoice tokens.txt"
call :check "%PF_DIR%\encoder.int8.onnx" "流式 encoder.int8.onnx"
call :check "%PF_DIR%\decoder.int8.onnx" "流式 decoder.int8.onnx"
call :check "%PF_DIR%\tokens.txt" "流式 tokens.txt"
echo.

if "%FAILED%"=="1" (
    echo [结果] 有文件没有下载成功，见上面标记为「缺失」的行。
    echo        可以再运行一次本脚本，已完成的文件会自动跳过并续传。
    goto :end
)

if exist "%SV_DIR%\model.int8.onnx" (
    echo [结果] 整段打印模式可用。
) else (
    echo [结果] 缺少 SenseVoice 模型，程序无法启动识别。
    goto :end
)

if exist "%PF_DIR%\encoder.int8.onnx" if exist "%PF_DIR%\decoder.int8.onnx" (
    echo [结果] 流式输出模式可用。
) else (
    echo [提示] 流式模型不全，程序会自动退回「整段打印」，不影响使用。
)

echo.
echo 下一步：
echo   1. 安装依赖： py -3.12 -m pip install -r requirements.txt
echo   2. 启动程序： py -3.12 语音输入.py

:end
echo.
pause
exit /b 0

:fail
echo.
pause
exit /b 1

rem ==================================================
rem  下载单个文件
rem  参数1 目标路径  参数2 相对地址  参数3 最小字节数  参数4 显示名
rem  已存在且大小达标则跳过；优先镜像，失败切官方源
rem ==================================================
:get
set "DEST=%~1"
set "REL=%~2"
set "MINSIZE=%~3"
set "TITLE=%~4"
set "CUR=0"

if exist "%DEST%" for %%A in ("%DEST%") do set "CUR=%%~zA"
if !CUR! GEQ %MINSIZE% (
    echo [跳过] %TITLE% 已存在
    exit /b 0
)

echo [下载] %TITLE%
curl -L --fail --retry 3 --retry-delay 2 -C - -o "%DEST%" "%HF1%/%REL%"
set "CUR=0"
if exist "%DEST%" for %%A in ("%DEST%") do set "CUR=%%~zA"
if !CUR! GEQ %MINSIZE% (
    echo [完成] %TITLE%
    exit /b 0
)

echo [重试] 镜像没成功，改用 HuggingFace 官方源……
curl -L --fail --retry 3 --retry-delay 2 -C - -o "%DEST%" "%HF2%/%REL%"
set "CUR=0"
if exist "%DEST%" for %%A in ("%DEST%") do set "CUR=%%~zA"
if !CUR! GEQ %MINSIZE% (
    echo [完成] %TITLE%
    exit /b 0
)

echo [失败] %TITLE% 下载不完整
set "FAILED=1"
exit /b 1

rem ==================================================
rem  校验单个文件
rem ==================================================
:check
set "F=%~1"
set "N=%~2"
if exist "%F%" (
    for %%A in ("%F%") do set "SZ=%%~zA"
    set /a "MB=!SZ!/1048576"
    echo   [OK]   !N!  !MB! MB
) else (
    echo   [缺失] !N!
    set "FAILED=1"
)
exit /b 0
