# 安装与依赖

> [← 返回 README](../README.md) · [模型清单与下载](models.md) · [配置（.env 与环境变量）](config.md)

## 依赖

全部装在本仓库自己的 venv 里（Python 3.11）：

```
<工具目录>/.venv                              # Python 3.11
    crispasr==0.8.55          # 推理后端（ASR / 对齐 / 文本 LLM），按平台取构建，见下
    numpy                     # ASR / 对齐 / 文本 LLM 全走这个库
    unbabel-comet==2.2.7 + entmax # CometKiwi 打分（多引擎择优时才加载）
    setuptools<81             # unbabel-comet 依赖 pkg_resources
    zhconv                    # 简繁转换
    python-dotenv             # 读 .env（没装也能跑，走内置解析）
    torch / transformers / sentencepiece   # 只有启用 NLLB 时才需要（现在闲置）
```

CrispASR 的版本统一锁 0.8.55，`requirements.txt` 用平台 marker 选构建，下载源不写进依赖文件。

| 平台 | 来源 | 后端 |
|---|---|---|
| Windows x64 | 官方 release 的 `+vulkan` wheel（PyPI 上没有这个构建） | Vulkan（含 `ggml-vulkan.dll`） |
| macOS arm64 | PyPI wheel（Apple Silicon 构建） | Metal |
| Linux x86_64 / arm64 | PyPI wheel | 编译时的默认后端 |

macOS / Linux：

```sh
uv venv .venv
uv pip install --python .venv/bin/python -r requirements.txt
```

Windows x64：先从能访问的来源下载 `crispasr-0.8.55+vulkan-py3-none-win_amd64.whl`，
放在仓库目录，再运行：

```bat
uv venv .venv
uv pip install --python .venv\Scripts\python.exe .\crispasr-0.8.55+vulkan-py3-none-win_amd64.whl -r requirements.txt
```

ffmpeg / ffprobe 用你自己装的那份，路径写在 `.env` 的 `ZHSUB_FFMPEG` /
`ZHSUB_FFPROBE`（不要 `ffprobe` 时会去 `ffmpeg` 同目录找；只给目录写 `ZHSUB_FFMPEG_DIR`
也行，会自动找 `ffbin-*/win32` 子目录）。都找不到才退回 `PATH`。

- Windows：从 [gyan.dev](https://www.gyan.dev/ffmpeg/builds/) 或
  [BtbN builds](https://github.com/BtbN/FFmpeg-Builds/releases) 下静态包，把
  `bin\ffmpeg.exe` / `bin\ffprobe.exe` 的路径填进 `.env`。
- macOS：`brew install ffmpeg`，路径一般是 `/opt/homebrew/bin/ffmpeg`（Apple Silicon）
  或 `/usr/local/bin/ffmpeg`（Intel）。
- Linux：发行版包管理器装，或直接用 `PATH` 里的 `ffmpeg`（`.env` 里就不必写）。
