# 安装与依赖

> [← 返回 README](../README.md) · [模型清单与下载](models.md) · [配置（.env 与环境变量）](config.md)

## 依赖

全部装在本仓库自己的 venv 里：

```
<工具目录>\.venv                                 # Python 3.11.18
    crispasr==0.8.55+vulkan   # 官方 Windows Vulkan wheel（含 ggml-vulkan.dll）
    numpy                    # ASR / 对齐 / 文本 LLM 全走这个库
    unbabel-comet + entmax    # CometKiwi 打分（多引擎择优时才加载）
    setuptools<81             # unbabel-comet 依赖 pkg_resources
    zhconv                    # 简繁转换
    python-dotenv             # 读 .env（没装也能跑，走内置解析）
    torch / transformers / sentencepiece   # 只有启用 NLLB 时才需要（现在闲置）
```

ffmpeg / ffprobe 用你自己装的那份，路径写在 `.env` 的 `ZHSUB_FFMPEG` /
`ZHSUB_FFPROBE`（不要 `ffprobe` 时会去 `ffmpeg` 同目录找；只给目录写 `ZHSUB_FFMPEG_DIR`
也行，会自动找 `ffbin-*/win32` 子目录）。都找不到才退回 `PATH`。

Windows 上从 [gyan.dev](https://www.gyan.dev/ffmpeg/builds/) 或
[BtbN builds](https://github.com/BtbN/FFmpeg-Builds/releases) 下一个静态包即可，
解压后把 `binfmpeg.exe` / `binfprobe.exe` 的路径填进 `.env`。
