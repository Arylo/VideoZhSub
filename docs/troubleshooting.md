# 排错与已知限制

> [← 返回 README](../README.md) · [引擎、速度与评分](engines.md) · [流水线详解](pipeline.md)

## ⚠️ 显存耗尽（ErrorOutOfDeviceMemory / 0xe06d7363）

整批拖 15 个文件只成功前 2 个、后面每个都在 ASR 阶段秒失败，日志里是：

```
[Gemma3/翻译] 本批翻译失败([WinError -529697949] Windows Error 0xe06d7363)
.llama_model_load: error loading model: vk::Queue::submit: ErrorOutOfDeviceMemory
```

`0xe06d7363` 就是 MSVC 的 C++ 异常码：llama.cpp 在 Vulkan 显存分配失败时抛出，
隔着 ctypes 冒到 Python 这边。一个进程里先攒下两路 4B 会话，再开清洗/识别会话，
核显的 ~12 GB 设备内存就满了；**满了之后那个进程里的 Vulkan 会话会永久失效**，
于是后面每个文件都死在
`crispasr_session_open_with_params`。现在的处理：

1. 队列里每个视频单独起进程（`--no-isolate` 可关掉，慢一点但状态最干净）
2. 文本模型 `n_ctx` 默认 4096（`services/llm.py: DEFAULT_N_CTX`），4B 起步、不叠会话；
   想让某一路少上 GPU，改 `modelhub/params.py: engine_layers()` 的返回（没有配置入口了）
3. 模型加载失败 / 生成报错 → 自动关掉换 CPU 重开一次，不会整路空转
4. 一条横幅里的 `✔` 在 GBK 控制台下也不会再弄崩进程

## ⚠️ Vulkan 上的一个坑（已绕过）

Radeon 780M（RDNA3，gfx1103）在 Vulkan 下走 **coopmat** 路径会让进程直接
`0xC0000409` 崩溃（加载模型后无声退出，Python 都来不及抛异常）。逐项二分的结果：

| 组合 | 结果 |
|---|---|
| 默认（coopmat 开） | ❌ crash |
| `flash_attn=False` / `n_gpu_layers=1` | ❌ crash |
| `GGML_VK_DISABLE_COOPMAT2=1` / `DISABLE_F16=1` | ❌ crash |
| **`GGML_VK_DISABLE_COOPMAT=1`** | ✅ 正常 |

`asr_crisp.gpu_backend()` 和 `llm_local.LocalLLM` 都会自动 `setdefault` 这个变量。

## 已知限制

- `qwen3-asr-1.7b-ja-anime` 是**日语动画/游戏**微调：日语最好，中文/英文可用但偶尔串味。
- 校对是逐块（≤60 s）做的，跨块的长句不会合并；块边界落在静音点，影响很小。
- 清洗只跑模型表里 role 含 `clean` 的那几路（按模型文件去重，同一份 gguf 不会洗两遍）。
  四路都翻一遍大约「行数 × 4 秒」，但记忆库命中后基本不花时间。
- 新增模型不用重跑旧片：库里已有的行直接复用，新模型自动补齐自己那一列并参与一次评分。
- 缺模型文件时只打一行 `跳过（还没有模型文件：xxx）`，不影响其他引擎。
- 两版清洗结果不同时，原文 srt 用主模型那一版，译文则各按各自那一版翻译，再由 CometKiwi 裁决。
- 四路性格参考（实测）：GalTransl v4 口语/黄暴场景最像人话（均分最高），
  Hy-MT3 1.8B 性价比很好，TranslateGemma 4B 偏“正剧”风格，Qwen3 1.7B 快但偶发漏翻。
- 小模型清洗偶尔偏激进（把「お前、」这种称呼一起删掉）。
- CometKiwi 是 **reference-free** 打分，衡量"译文与原文的语义一致性"，不是让人读起来更通顺。
- CrispASR 的原生日志（Vulkan 设备信息、GGUF 失败原因）会打到控制台，属正常输出；
  llama.cpp 加载文本模型时的海量日志已被脚本重定向屏蔽。
