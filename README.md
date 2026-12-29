# 视频 → 中文字幕

视频或整个文件夹交给它，一个一个排队处理，中文字幕直接落在源视频旁边。
识别 → 清洗 → 翻译择优，全程在本地完成。

## 快速开始

### macOS（Apple Silicon）

```sh
# 1) 装依赖（一次性）
uv venv --python 3.11 .venv
uv pip install --python .venv/bin/python -r requirements.txt

# 2) ffmpeg（自带 libass/libx264）
brew install ffmpeg

# 3) 先按下方「模型准备」放好所需模型，再跑（结果写在源视频旁边）
.venv/bin/python zhsub.py ~/Downloads/a.mp4 --both
```

macOS 默认用 Metal 后端、`libx264` 烧字幕、随仓库的思源黑体
（`assets/fonts`，SIL OFL 1.1）；数据目录默认
`~/Library/Application Support/VideoZhSub`。ffmpeg 在 `PATH` 里就不用写 `.env`。

### Windows

```bat
:: 1) 装依赖（一次性）
uv venv .venv
uv pip install --python .venv\Scripts\python.exe -r requirements.txt

:: 2) 告诉它 ffmpeg 在哪（其余都有默认值）
copy .env.example .env
::   然后编辑 .env，把 ZHSUB_FFMPEG 改成你自己的 ffmpeg.exe

:: 3) 跑（可以一次给多个文件 / 文件夹，结果写在源视频旁边）
.venv\Scripts\python.exe zhsub.py "D:\a.mp4"
```

细节见 [安装与依赖](videosub/docs/install.md) 与 [配置](videosub/docs/config.md)；Windows 的
`+vulkan` wheel 须按安装文档下载，不能只靠 PyPI。

### 模型准备（两平台相同）

先按 [模型清单与下载](videosub/docs/models.md) 的解析规则，将 VAD、ASR、清洗、翻译模型放入
数据目录的 `models/`；CometKiwi 择优还需检查点、`hparams.yaml` 与离线 tokenizer 缓存。
`python zhsub.py --print-models` 可查缺失文件；`python -m videosub.modelhub fetch hy_mt`
可直接下载官方翻译 GGUF（默认跳过已有文件，加 `--force` 才重新下载覆盖）。标为手动下载的模型不会由此命令自动补齐。

## 常用命令

前提：已激活 venv（`.venv\Scripts\activate`）；没激活就把下面的 `python` 换成 `.venv\Scripts\python.exe`。

```bat
python zhsub.py "D:\a.mp4"                 :: 只出 .zh.srt（默认）
python zhsub.py "D:\a.mp4" --both          :: 字幕 + 烧好的成片
python zhsub.py "D:\a.mp4" --fast          :: 快速模式（主力 + 随机补位，再复译质量最差那 10% 的行）
python zhsub.py "D:\视频目录" --recursive   :: 整个目录，多个文件夹排队
python zhsub.py --memory-report             :: 看翻译记忆库里各引擎的均分
python zhsub.py --print-models              :: 每个模型解析到哪个文件（排查缺模型）
python cli/doctor.py                        :: 本机体检（目录 / 迁移 / 六类模型 / ffmpeg，缺什么直接说）
python cli/migrate.py --status              :: 看迁移跑没跑全（主流程启动时自动跑）
python cli/sync.py                         :: 手动同步远端（需 .env 配同步地址 + token）
```

全部选项见 [用法](videosub/docs/usage.md)。

## 文档

| 文件 | 内容 |
|---|---|
| [项目总架构](docs/architecture.md) | 本机程序、云端服务与存储的组成部分和职责边界 |
| [总流程图](docs/workflow.md) | 一次命令从准备到字幕、可选同步与最终退出的完整路径 |
| [安装与依赖](videosub/docs/install.md) | venv、crispasr wheel、ffmpeg/ffprobe 从哪来 |
| [用法](videosub/docs/usage.md) | 命令行选项、生成哪些文件、快速模式、重跑与覆盖策略、并发锁 |
| [配置](videosub/docs/config.md) | 没有配置层：`.env` 里的本机差异、环境变量总表 |
| [流水线详解](videosub/docs/pipeline.md) | 识别 → 对齐 → 清洗融合 → 翻译 → 择优 → 烧字幕；VAD |
| [本地架构](videosub/docs/architecture.md) | 入口、管线、模型、服务、本地数据与可选的云端连接 |
| [本地数据库结构](videosub/docs/database.md) | SQLite 八张当前表的字段、逻辑关系和同步编号列 |
| [升级与恢复本地数据库](videosub/docs/upgrade.md) | 旧库备份、执行迁移、升级后核对、失败回滚与 `_old_*` 表保留 |
| [不同流程的流程图](videosub/docs/flows.md) | 主流程、缓存与分段来源、翻译择优、快速模式、同步细分支 |
| [引擎、速度与评分](videosub/docs/engines.md) | 引擎清单与体检、实测速度、CometKiwi 口径、两条管线 |
| [模型清单与下载](videosub/docs/models.md) | `videosub/modelhub`：支持哪些模型、mapping、`list`/`verify`/`fetch` |
| [翻译记忆库与统计](videosub/docs/memory.md) | 表结构、每集报告 |
| [远端同步（可选）](videosub/docs/sync.md) | `videosub-cf` 远端库、推拉时机、失败语义、token 放 KV |
| [云端架构](videosub-cf/docs/architecture.md) | Worker 的 HTTP 外壳、接口服务、数据访问与部署边界 |
| [云端数据库结构](videosub-cf/docs/database.md) | D1 五张表的字段、主键、索引和同步编号关系 |
| [云端部署与接口](videosub-cf/README.md) | Worker 的首次部署、D1/KV、接口和测试入口 |
| [排错与已知限制](videosub/docs/troubleshooting.md) | 显存耗尽、Vulkan 的坑、macOS（Metal / COMET / 字体）的坑、能力边界 |
| [目录结构与开发](.agents/docs/dev.md) | 代码结构（分层 / 每个目录放什么）、改动约定 |
| [提交信息](.agents/docs/commit.md) | commit message 的格式、type / scope 清单、提交前检查 |
| [工单操作](.agents/skills/ticket/SKILL.md) | ticket CLI：工单、计划、评论、状态与版本变更 |
| [里程碑操作](.agents/skills/milestone/SKILL.md) | milestone CLI：版本三态、编号计划、发布联动与工单清单 |
| [评审循环](.agents/skills/loop-review/SKILL.md) | 对计划或未提交代码独立评审、复核，按证据修订直到同一版通过 |
| [里程碑规则](.agents/docs/rules/milestones/milestone-documents.md) | 版本状态的约束、清单派生与校验 |
