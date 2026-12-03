# 视频 → 中文字幕（拖放即用）

把视频或**多个文件夹**拖到桌面上的 **`视频生成中文字幕.bat`**，队列排队、一个一个处理，
在视频**同目录**生成：

| 文件 | 说明 | 默认 |
|---|---|---|
| `原名.<语种>.srt` | **原文**字幕：日文 `原名.ja.srt`、英文 `原名.en.srt`…（**翻译之前**就写盘，译文出问题也能直接用） | ✅ |
| `原名.zh.srt` | 中文字幕（带时间轴） | ✅ |
| `原名.mp4` | 烧好中文字幕的成片（源文件已是 `.mp4` 时叫 `原名_中文字幕.mp4`） | 需要时加 `--both` |

- 源语言本来就是中文时不写原文 srt（`原名.zh.srt` 就是原文）。
- 不想保留原文 srt：改 `videosub/services/subtitles.py` 里的 `keep_source_srt` 默认值（现在没有配置文件了）。
- **已生成过就自动跳过**（重复拖同一批文件夹不会重跑）。`--redo` 强制重算。

## 快速开始

```bat
:: 1) 装依赖（一次性）
uv venv .venv
uv pip install --python .venv\Scripts\python.exe -r requirements.txt

:: 2) 告诉它 ffmpeg 在哪（其余都有默认值）
copy .env.example .env
::   然后编辑 .env，把 ZHSUB_FFMPEG 改成你自己的 ffmpeg.exe

:: 3) 拖视频 / 文件夹到桌面上的「视频生成中文字幕.bat」
::    或者命令行直接跑（结果写在源视频旁边）
.venv\Scripts\python.exe zhsub.py "D:\a.mp4"
```

细节见 [安装与依赖](docs/install.md) 与 [配置](docs/config.md)。

## 常用命令

```bat
python zhsub.py "D:\a.mp4"                 :: 只出 .zh.srt（默认）
python zhsub.py "D:\a.mp4" --both          :: 字幕 + 烧好的成片
python zhsub.py "D:\a.mp4" --fast          :: 快速模式（桌面那个 .bat 就是这条）
python zhsub.py "D:\视频目录" --recursive   :: 整个目录，多个文件夹排队
python zhsub.py --memory-report             :: 看翻译记忆库里各引擎的均分
python zhsub.py --print-models              :: 每个模型解析到哪个文件（排查缺模型）
```

全部选项见 [用法](docs/usage.md)。

## 文档

| 文件 | 内容 |
|---|---|
| [安装与依赖](docs/install.md) | venv、crispasr wheel、ffmpeg/ffprobe 从哪来 |
| [用法](docs/usage.md) | 命令行选项、快速模式、重跑与覆盖策略、并发锁 |
| [配置](docs/config.md) | 没有配置层：`.env` 里的本机差异、环境变量总表 |
| [流水线详解](docs/pipeline.md) | 识别 → 对齐 → 清洗融合 → 翻译 → 择优 → 烧字幕；VAD |
| [引擎、速度与评分](docs/engines.md) | 引擎清单与体检、实测速度、CometKiwi 口径、两条管线 |
| [模型清单与下载](docs/models.md) | `videosub/modelhub`：支持哪些模型、mapping、`list`/`verify`/`fetch` |
| [翻译记忆库与统计](docs/memory.md) | 表结构、每集报告、跨集统计 |
| [排错与已知限制](docs/troubleshooting.md) | 显存耗尽、Vulkan 的坑、能力边界 |
| [目录结构与开发](docs/dev.md) | 代码结构（分层 / 每个目录放什么）、改动约定 |
| [提交信息](docs/commit.md) | commit message 的格式、type / scope 清单、提交前检查 |

## 已知限制

- `qwen3-asr-1.7b-ja-anime` 是**日语动画/游戏**微调：日语最好，中文/英文可用但偶尔串味。
- 校对逐块（≤60 s）做，跨块长句不合并（块边界落在静音点，影响很小）。
- CometKiwi 是 **reference-free** 打分，衡量语义一致性，不等于读起来更通顺。

其余限制（清洗偏激进、小模型漏翻、CrispASR 日志等）见
[排错与已知限制](docs/troubleshooting.md)。
