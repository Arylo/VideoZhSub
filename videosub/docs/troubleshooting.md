# 排错与已知限制

> [← 返回 README](../../README.md) · [引擎、速度与评分](engines.md) · [流水线详解](pipeline.md)

## ⚠️ 显存耗尽（ErrorOutOfDeviceMemory / 0xe06d7363）

批量处理时，若前几个视频成功、后续视频在 ASR 阶段立即失败，检查日志是否包含：

```text
18:35:51 [警告] Gemma3 本批翻译失败([WinError -529697949] Windows Error 0xe06d7363)
.llama_model_load: error loading model: vk::Queue::submit: ErrorOutOfDeviceMemory
```

第一行是本程序写的警告（时间和标签以实际输出为准）；第二行是 llama.cpp 的第三方原始输出，不带日志标签。

`0xe06d7363` 就是 MSVC 的 C++ 异常码：llama.cpp 在 Vulkan 显存分配失败时抛出，
隔着 ctypes 冒到 Python 这边。一个进程里先攒下两路 4B 会话，再开清洗/识别会话，
核显的 ~12 GB 设备内存就满了；**满了之后那个进程里的 Vulkan 会话会永久失效**，
于是后面每个文件都死在
`crispasr_session_open_with_params`。资源隔离与降级行为如下：

1. 队列里每个视频都单独起进程（固定行为，不能关闭）
2. 文本模型 `n_ctx` 默认 4096（`services/llm.py: DEFAULT_N_CTX`），4B 起步、不叠会话；
   GPU 层数由 `modelhub/params.py: engine_layers()` 的返回值决定
3. 模型加载失败 / 生成报错 → 自动关掉换 CPU 重开一次，不会整路空转
4. 输出字符按控制台编码替换降级（含 GBK 控制台），不会因单个符号崩溃

## ⚠️ Vulkan coopmat 兼容性（AMD RDNA3）

部分 AMD RDNA3 核显在 Vulkan 下走 **coopmat** 路径会让进程直接
`0xC0000409` 崩溃（加载模型后无声退出，Python 都来不及抛异常）。
应设 **`GGML_VK_DISABLE_COOPMAT=1`** 禁用该路径；`flash_attn=False` / `n_gpu_layers=1`
以及 `GGML_VK_DISABLE_COOPMAT2=1` / `DISABLE_F16=1` 不能规避此问题。

`asr_crisp.gpu_backend()` 和 `llm_local.LocalLLM` 都会自动 `setdefault` 这个变量
（只在走 Vulkan 时设，macOS 的 Metal 不读它）。

## macOS（Apple Silicon）

macOS 上没有 Vulkan：crispasr 走 **Metal**（日志里是
`crispasr_init_gpu_backend: using preferred GPU backend: MTL0`，后面的设备名才是真后端证据），
烧字幕默认 **libx264**（`services/media.py: default_encoder()`），不碰 AMF。

- **字体**：libass 在 macOS 上走 CoreText，不是 fontconfig。`PingFang SC` 这类系统族名在
  libass 里取不到字形（逐字报 `Glyph 0xXXXX not found`、`failed to find any fallback`，
  最后渲出一片方框），所以默认用仓库自带的思源黑体：
  `assets/fonts/SourceHanSansSC-Regular.otf`（Adobe 2.005R，OFL 1.1，见同目录 LICENSE）。
  `media.burn()` 会自动给 `ass` 滤镜加 `:fontsdir=<仓库>/assets/fonts`；
  **目录没了会直接报错**，不会静默回落系统字体。
  自检：`ffmpeg -loglevel info ...` 里出现
  `fontselect: (Source Han Sans SC, 400, 0) -> SourceHanSansSC-Regular` 才对。
- **ffmpeg**：`brew install ffmpeg` 的包已带 `libass` / `libx264`；`ffmpeg -filters | grep -w ass`
  查不到就是装错了包。路径在 `PATH` 里就不必写进 `.env`。
- **CometKiwi**：`comet==2.2.7` 的 `predict()` 在 MPS 可用时会给 DataLoader 传
  `multiprocessing_context="fork"`，而 `num_workers` 默认是 `2*gpus`（CPU 打分时就是 0），
  于是抛 `ValueError: multiprocessing_context can only be used with multi-process loading`。
  适配层显式传 `num_workers=1`，满足多进程加载要求。2.2.7 不支持 `gpus=None`，会抛
  `TypeError: '>' not supported between instances of 'NoneType' and 'int'`。
- **数据目录**：默认 `~/Library/Application Support/VideoZhSub`（macOS 惯例），
  想换就设 `ZHSUB_HOME`；`models` / `cache` / `work` 都是它下面的固定子目录。

## 路径与分段日志

- **Windows 路径分隔符**：`env.expand('%ZHSUB_HOME%/models')` 只展开变量，结果可能是
  `C:\…\VideoZhSub/models`，混合分隔符不影响路径解析；
  需要规范化路径时用 `env.normalize()`。
- **段数口径**：`识别完成: N 段（对齐前）` 是 ASR 原始分段（每块可能多段），
  `对齐重建 M 段 (原 N 段)` 是按标点/停顿重建后的字幕段，M ≠ N 属正常。

## 已知限制

- `qwen3-asr-1.7b-ja-anime` 是**日语动画/游戏**微调：日语最好，中文/英文可用但偶尔串味。
- 校对是逐块（≤60 s）做的，跨块的长句不会合并；块边界落在静音点，影响很小。
- 清洗只跑模型表里 role 含 `clean` 的那几路（按模型文件去重，同一份 gguf 不会洗两遍）。
  四路都翻一遍大约「行数 × 4 秒」，但记忆库命中后基本不花时间。
- 新增模型不用重跑旧片：库里已有的行直接复用，新模型自动补齐自己那一列并参与一次评分。
- 自动模式只选本机有文件的模型；显式 `--engines` / `--polish` 缺文件时启动即报错。
  已选中的模型若在运行时加载不到文件，只打一行 `跳过（还没有模型文件：xxx）`，不影响其他引擎。
- 两版清洗结果不同时，原文 srt 用主模型那一版，译文则各按各自那一版翻译，再由 CometKiwi 裁决。
- 四路性格参考（实测）：GalTransl v4 口语/黄暴场景最像人话（均分最高），
  Hy-MT3 1.8B 性价比很好，TranslateGemma 4B 偏“正剧”风格，Qwen3 1.7B 快但偶发漏翻。
- 小模型清洗偶尔偏激进（把「お前、」这种称呼一起删掉）。
- CometKiwi 是 **reference-free** 打分，衡量"译文与原文的语义一致性"，不是让人读起来更通顺。
- CrispASR 的原生日志（Vulkan 设备信息、GGUF 失败原因）会打到控制台，属正常输出；
  llama.cpp 加载文本模型时的海量日志已被脚本重定向屏蔽。
