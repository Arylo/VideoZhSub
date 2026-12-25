# 配置（只有 `.env`，没有配置文件）

> [← 返回 README](../../README.md) · [安装与依赖](install.md) · [用法](usage.md) · [远端同步（可选）](sync.md)

## 一句话

**配置按职责划分。** 行为由代码默认值决定，模型参数与 prompt 跟着模型走
（`videosub/modelhub/adapters/*.json`），**只把「这台机器不一样」的写进 `.env`**。

| 想改什么 | 改哪里 |
|---|---|
| 用哪些翻译引擎 | 自动候选只取模型表里 `role` 含 `translate`、本机 `status=ok` 且路径非空的模型；临时换用 `--engines hy_mt,galtransl` |
| 某个引擎的参数 / prompt（NLLB 批量、CAT 单句 prompt、CometKiwi 批量/常驻、VAD 阈值） | 该模型的 `videosub/modelhub/adapters/<模型>.json` 的 `options` / `prompt` |
| 某个模型在本机跑不起 | `python cli/check_engines.py` 对受支持模型体检，结果更新 `model_file`，失败记 `error` / `missing`；修复后重检 |
| catalog 全局停用某模型 | 人工在适配器 JSON 声明 `"status": "disabled"`，再 `python -m videosub.modelhub db sync`；这不是本机故障标记，恢复后也须先 `pending` 再体检 |
| 用某个具体的 gguf 文件 | 放进 `<ZHSUB_HOME>/models`，文件名符合该模型的 `pattern`（`adapters/*.json`） |
| 识别后端、切块、GPU 开关 | 代码默认值（`videosub/services/asr.py` 的 `default_backend()`、`videosub/utils/audio.py`、`silero-vad.json`）；确实要改就改代码/适配器 |
| 字幕字体、每行字数、双语 | `videosub/services/subtitles.py` 的默认参数（字体走 `env.font_family()`：macOS 思源黑体，Windows 雅黑） |
| 数据目录、ffmpeg 在哪、HF 缓存/镜像 | `.env`（下表） |

## 代码默认值在哪（这些**没有**配置项）

`cfg` 是运行时上下文（由 `pipelines/main.py` + `modelhub.apply()` 组装），不是配置文件。
下面这些只能改代码里的默认值：

| 想改什么 | 改哪里 |
|---|---|
| 切块时长（`asr.chunk_seconds`） | `utils/audio.py` 的 `DEFAULT_CHUNK` |
| 识别/对齐线程数、单块上限 | `utils/audio.py` 的 `n_threads()` / `chunk_seconds()` 默认值 |
| 识别开关（VAD / 对齐 / 保留 wav）、GPU 后端 | `pipelines/main.py`、`pipelines/steps.py` 里 `cfg.get("asr", ...)` 的默认值 |
| 文本模型的上下文/批次/温度/输出上限 | `services/llm.py` 的 `DEFAULT_N_CTX` 与 `LocalLLM.__init__` |
| 清洗开关与融合策略（strict / loose / majority） | `pipelines/clean.py` 的 `run_cleanups()` |
| 择优方式 / 是否重译 / 目标语种 / 双语字幕 | `pipelines/translate.py`、`pipelines/steps.py` 的 `translate()` / `write_outputs()` |
| 字幕字号、行数、边距、是否留原文 | `services/subtitles.py` 的 `geometry()` / `write_source_srt()` |
| 烧字幕编码器 / CRF / 预设 / 音频码率 / 字体目录 | `services/media.py` 的 `burn()`（macOS 默认 `libx264` + `assets/fonts`，Windows 默认 `h264_amf`） |
| 跑完是否留着 `work/` 目录 | `pipelines/steps.py` 的 `keep_work` 默认值 |

> 反向来看：**真正能从外部改**的只有 `.env`（下表）、`--xx` 命令行参数、
> 以及 `videosub/modelhub/adapters/*.json` 的 `options` / `prompt` / `status`。

## 环境变量总表

变量名、默认值、说明都只写在 `videosub/utils/env.py` 的 `SPEC` 里；
`.env.example` 由它生成（`python cli/gen_env_example.py`，`--check` 校验是否漂移）。

| 变量 | 默认 | 作用 |
|---|---|---|
| `ZHSUB_HOME` | Windows: %LOCALAPPDATA%\VideoZhSub；macOS: ~/Library/Application Support/VideoZhSub | 数据根目录；不写就用上面的平台默认值，models / cache / work 是它下面的固定子目录，不单独设变量 |
| `ZHSUB_FFMPEG` | PATH 自动找（Windows 常见 C:\ffmpeg\bin\ffmpeg.exe） | ffmpeg 可执行文件；不写就按 ZHSUB_FFMPEG_DIR / 仓库内 bin / PATH 顺序找，也认 FFMPEG_PATH |
| `ZHSUB_FFPROBE` | ffmpeg 同目录 → PATH | ffprobe 可执行文件；也认 FFPROBE_PATH |
| `ZHSUB_FFMPEG_DIR` | 无 | 只给目录也行：自动找 ffbin-*（Windows 还认 win32） |
| `HF_HOME` | ZHSUB_HOME/models/hf | HuggingFace 缓存（CometKiwi / NLLB 用） |
| `HF_ENDPOINT` | 官方地址 | 下载镜像（cli/fetch_models.py 默认用镜像） |
| `HF_HUB_ENABLE_HF_TRANSFER` | 1（fetch_models 设） | 多线程下载，需要 hf_transfer；出问题就设 0 |
| `HF_HUB_ENABLE_XET` | 0 | 下载器 Xet 开关；1/true/yes 允许使用，镜像下载建议保持关闭 |
| `HF_HUB_DISABLE_XET` | 1（未启用 Xet 时） | HuggingFace Hub 禁用 Xet；显式设置优先于下载器默认值 |
| `HF_HUB_OFFLINE` | 1（prepare_hf_env 设） | 断网也不去问 HuggingFace |
| `TRANSFORMERS_OFFLINE` | 1（同上） | 同上 |
| `TRANSFORMERS_VERBOSITY` | critical | 压掉 transformers 的噪声日志 |
| `GGML_VK_DISABLE_COOPMAT` | 1（走 Vulkan 时） | 部分 AMD 核显（RDNA3）开 coopmat 会崩，别设成 0；Metal 不读这个 |
| `ZHSUB_SYNC_URL` |  | videosub-cf 地址；与 ZHSUB_SYNC_TOKEN 同时非空才启用远端同步 |
| `ZHSUB_SYNC_TOKEN` |  | 拉取远端记忆库 / 回推新数据的鉴权 token |
| `ZHSUB_SYNC_CHUNK` | 1000 | 拉取每页行数；未设、空、非整数或非正数时回退默认值 |
| `ZHSUB_SYNC_PUSH_CHUNK` | 250 | 推送每页行数；未设、空、非整数或非正数时回退默认值 |

## `.env` 示例

```ini
# 数据目录不填就用默认值（见上表；models/cache/work 都是它的子目录）
#ZHSUB_HOME=~/VideoZhSub
# ffmpeg 在 PATH 里就整段不用写；不在 PATH 才给绝对路径
# macOS
#ZHSUB_FFMPEG=/opt/homebrew/bin/ffmpeg
#ZHSUB_FFPROBE=/opt/homebrew/bin/ffprobe
# Windows
#ZHSUB_FFMPEG=C:/ffmpeg/bin/ffmpeg.exe
#ZHSUB_FFPROBE=C:/ffmpeg/bin/ffprobe.exe        # 不填就去 ffmpeg 同目录找
```

取值顺序：**已存在的系统环境变量 > 仓库根的 `.env` > 代码默认值**。
路径支持 `%LOCALAPPDATA%` / `%ZHSUB_HOME%` / `${ZHSUB_HOME}` 这类展开（统一由 `videosub/utils/env.py`
处理，POSIX 上的 `%VAR%` 也会展开）。

## 数据放在哪

根目录由 `ZHSUB_HOME` 决定（默认值见上表）：

| 子目录 | 内容 |
|---|---|
| `models/` | GGUF、NLLB 目录、CometKiwi 检查点、HF 缓存（`models/hf`） |
| `cache/` | `zhsub.db`（唯一的库：翻译记忆库 `line/tr/tr_sec/best` + 模型表 `model/model_file` + 迁移账本 `migrations`，WAL） |
| `work/` | 每集的中间件：`audio.wav`、`transcript.json`（`--clean-work` 清 audio） |

产出的字幕/成片写在**源视频旁边**，不在数据目录里。

## 常见操作

```bat
python -m videosub.modelhub db sync              :: 扫磁盘刷新模型表（= 新的「引擎清单」）
python -m videosub.modelhub db fast --set hy_mt galtransl   :: 固定快速模式主力
python -m videosub.modelhub db missing           :: 看出哪些模型文件缺
python cli/gen_env_example.py --check            :: 检查 .env.example 是否与 SPEC 漂移
python cli/check_engines.py                      :: GGUF 翻译体检，结果更新 model_file
```

新发现且有文件的模型先记 `pending`，通过体检才可进入自动候选；`db sync` 不会把 `pending` / `error`
仅凭文件存在变成 `ok`。路径/大小变化或缺失后重新找到的文件也回 `pending`。
当前体检跳过 NLLB，其新 `pending` 会被排除于自动翻译候选；也不覆盖其它角色，没有本机停用/解除 CLI。
非翻译角色尚未统一接入 DB 状态门禁，边界见 [引擎体检](engines.md#引擎体检)。
