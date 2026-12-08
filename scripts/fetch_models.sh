#!/usr/bin/env bash
# 拉取本地语音模型权重（sensevoice ASR + tts-aishell3 + tts-xiaoya）
# 来源：本仓库 Release models-v1（约 200M 压缩包，解包后 453M）
# 用法：bash scripts/fetch_models.sh [目标目录，默认 <项目根>/models]
set -euo pipefail

OWNER="zixi666"
REPO="jiatu-agent"
TAG="models-v1"
ROOT="${1:-$(cd "$(dirname "$0")/.." && pwd)/models}"
SHA="efe6403c8c2fb9257b3192a3537189929240d93eb98640d5f888345dfd69e1d4"
PKG="jiatu-models.tar.xz"
URL="https://github.com/${OWNER}/${REPO}/releases/download/${TAG}"

mkdir -p "$ROOT"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

echo "[1/3] 下载 $PKG"
if command -v gh >/dev/null 2>&1 && gh auth status >/dev/null 2>&1; then
  gh release download "$TAG" --repo "${OWNER}/${REPO}" --pattern "*.xz" --dir "$TMP" --clobber
else
  curl -fL --retry 3 --progress-bar -o "$TMP/$PKG" "${URL}/${PKG}"
fi

echo "[2/3] 校验 sha256"
echo "${SHA}  ${TMP}/${PKG}" | sha256sum -c -

echo "[3/3] 解包到 $(dirname "$ROOT")"
tar -xJf "${TMP}/${PKG}" -C "$(dirname "$ROOT")"

find "$ROOT" -name "*.onnx" -printf "%10s  %p\n" 2>/dev/null || true
du -sh "$ROOT"/* 2>/dev/null || true
echo "完成。若目录名与 .env 中 LOCAL_TTS_MODEL_DIR / LOCAL_ASR_MODEL_DIR 不一致，改 .env 指过去。"
