# 本地语音模型权重（不入 Git）

本目录存放 sherpa-onnx 运行所需的 ~450MB ONNX 权重，体积超过 GitHub 单文件 100MB 上限，
因此不纳入版本库。克隆后用脚本拉取：

```bash
bash scripts/fetch_models.sh
```

## 目录约定

| 目录 | 用途 | 关键文件 |
|---|---|---|
| `sensevoice/` | 短语音识别 ASR（int8 量化） | `model.int8.onnx`, `tokens.txt` |
| `tts-aishell3/` | 中文多说话人 TTS（VITS） | `model.onnx`, `lexicon.txt`, `tokens.txt`, `*.fst`, `rule.far` |
| `tts-xiaoya/` | 中文单说话人 TTS（VITS medium） | `zh_CN-xiao_ya-medium.onnx`, `*.json`, `lexicon.txt`, `*.fst` |

## 校验

```bash
ls -lh models/*/*.onnx
# sensevoice     ~229M
# tts-aishell3   ~204M
# tts-xiaoya     ~20M
```

缺失时应用会按 `.env` 中 `ASR_PROVIDER` / `TTS_PROVIDER` 自动降级到 Mock，不影响其余功能测试。
