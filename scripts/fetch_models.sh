#!/usr/bin/env bash
# 拉取本地语音模型权重（sensevoice ASR + 两个 VITS TTS），约 450MB
# 用法：bash scripts/fetch_models.sh [模型根目录，默认 ./models]
set -euo pipefail

ROOT="${1:-$(cd "$(dirname "$0")/.." && pwd)/models}"
BASE="${MODEL_MIRROR:-https://github.com/k2-fsa/sherpa-onnx/releases/download}"

mkdir -p "$ROOT"
cd "$ROOT"

fetch() {  # fetch <压缩包名>
  local name="$1"
  if [ -d "${name%%-*}" ] || [ -d "$name" ]; then echo "[skip] $name"; return; fi
  echo "[get ] $name"
  curl -fL --retry 3 -O "$BASE/$name.tar.bz2"
  tar xjf "$name.tar.bz2"
  rm -f "$name.tar.bz2"
}

# ASR: SenseVoice int8（多语种，含中文）
fetch "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17"
[ -d sensevoice ] || cp -r sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17 sensevoice

# TTS: 中文多说话人 VITS（aishell3，109 个说话人）
fetch "vits-icefall-zh-aishell3"
[ -d tts-aishell3 ] || cp -r vits-icefall-zh-aishell3 tts-aishell3

# TTS: 中文女声 medium（小雅）
fetch "vits-zh-hf-fanchen-C"   # 备用音色，若你已有 zh_CN-xiao_ya 可跳过

echo "---- 结果 ----"
find "$ROOT" -name "*.onnx" -printf "%s\t%p\n" | sort -n -r | head
echo "完成。若目录名与 .env 中 LOCAL_TTS_MODEL_DIR 不一致，改 .env 指过去即可。"
