# 配置（只有 `.env`，没有配置文件）

> [← 返回 README](../README.md) · [安装与依赖](install.md) · [用法](usage.md)

## 一句话

**没有 `config/` 了。** 行为由代码默认值决定，模型相关的东西跟着模型走
（`videosub/modelhub/adapters/*.json`），**只把「这台机器不一样」的写进 `.env`**。

| 想改什么 | 改哪里 |
|---|---|
| 用哪些翻译引擎 | 不用改：模型表里 `role` 含 `translate` 且本机有文件的都跑；临时换用 `--engines hy_mt,galtransl` |
| 某个引擎的参数 / prompt（NLLB 批量、CAT 单句 prompt、CometKiwi 批量/常驻、VAD 阈值） | 该模型的 `videosub/modelhub/adapters/<模型>.json` 的 `options` / `prompt` |
| 某个模型不能用 / 想临时停用 | 同一个 json 里 `"status": "disabled"`，再 `python -m videosub.modelhub db sync` |
| 用某个具体的 gguf 文件 | 放进 `%ZHSUB_HOME%\models`，文件名符合该模型的 `pattern`（`adapters/*.json`） |
| 识别后端、切块、GPU 开关 | 代码默认值（`videosub/utils/audio.py`、`videosub/modelhub/adapters/silero-vad.json`）；确实要改就改代码/适配器 |
| 字幕字体、每行字数、双语 | `videosub/services/subtitles.py` 的默认参数 |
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
| 烧字幕编码器 / CRF / 预设 / 音频码率 | `services/media.py` 的 `burn()` |
| 跑完是否留着 `work/` 目录 | `pipelines/steps.py` 的 `keep_work` 默认值 |

> 反向来看：**真正能从外部改**的只有 `.env`（下表）、`--xx` 命令行参数、
> 以及 `videosub/modelhub/adapters/*.json` 的 `options` / `prompt` / `status`。

## 环境变量总表

变量名、默认值、说明都只写在 `videosub/utils/env.py` 的 `SPEC` 里；
`.env.example` 由它生成（`python cli/gen_env_example.py`，`--check` 校验是否漂移）。

| 变量 | 默认 | 作用 |
|---|---|---|
| `ZHSUB_HOME` | %LOCALAPPDATA%\VideoZhSub | 数据根目录；models / cache / work 是它下面的固定子目录，不单独设变量 |
| `ZHSUB_FFMPEG` | 无（必填） | ffmpeg.exe；也认通用的 `FFMPEG_PATH` |
| `ZHSUB_FFPROBE` | ffmpeg 同目录 → PATH | ffprobe.exe；也认通用的 `FFPROBE_PATH` |
| `ZHSUB_FFMPEG_DIR` | 无 | 只给目录也行：自动找 ffbin-*/win32 |
| `HF_HOME` | %ZHSUB_HOME%\models\hf | HuggingFace 缓存（CometKiwi / NLLB 用） |
| `HF_ENDPOINT` | 官方地址 | 下载镜像（cli/fetch_models.py 默认用镜像） |
| `HF_HUB_ENABLE_HF_TRANSFER` | 1（fetch_models 设） | 多线程下载，需要 hf_transfer；出问题就设 0 |
| `HF_HUB_OFFLINE` | 1（prepare_hf_env 设） | 断网也不去问 HuggingFace |
| `TRANSFORMERS_OFFLINE` | 1（同上） | 同上 |
| `TRANSFORMERS_VERBOSITY` | critical | 压掉 transformers 的噪声日志 |
| `GGML_VK_DISABLE_COOPMAT` | 1（走 Vulkan 时） | 核显开 coopmat 可能直接崩，别设成 0 |

## `.env` 示例

```ini
# 数据目录不填就用默认值（见上表；models/cache/work 都是它的子目录）
#ZHSUB_HOME=D:/VideoZhSub
ZHSUB_FFMPEG=C:/ffmpeg/bin/ffmpeg.exe          # ← 必填
#ZHSUB_FFPROBE=C:/ffmpeg/bin/ffprobe.exe        # 不填就去 ffmpeg 同目录找
```

取值顺序：**已存在的系统环境变量 > 仓库根的 `.env` > 代码默认值**。
路径支持 `%LOCALAPPDATA%` / `${ZHSUB_HOME}` 这类展开（统一由 `videosub/utils/env.py` 处理）。

## 数据放在哪

根目录由 `ZHSUB_HOME` 决定（默认值见上表）：

| 子目录 | 内容 |
|---|---|
| `models/` | GGUF、NLLB 目录、CometKiwi 检查点、HF 缓存（`models/hf`） |
| `cache/` | `zhsub.db`（唯一的库：翻译记忆库 `line/tr/best` + 模型表 `model`，WAL） |
| `work/` | 每集的中间件：`audio.wav`、`payload.json`（`--clean-work` 清 audio） |

产出的字幕/成片写在**源视频旁边**，不在数据目录里。

## 常见操作

```bat
python -m videosub.modelhub db sync              :: 扫磁盘刷新模型表（= 新的「引擎清单」）
python -m videosub.modelhub db fast --set hy_mt galtransl   :: 固定快速模式主力
python -m videosub.modelhub db missing           :: 看出哪些模型文件缺
python cli/gen_env_example.py --check            :: 检查 .env.example 是否与 SPEC 漂移
python cli/check_engines.py --disable-bad        :: 跑不起的模型在其 json 里标 disabled
```
