# VZS-26 评估 Python 模型调用使用 NobodyWho

- 状态：ToDo
- 目标版本：未排期
- 当前计划：无

## 背景

当前 Python 侧本地 GGUF 文本模型（清洗、翻译等）通过 `videosub/services/llm.py` 调用 llama.cpp 会话引擎，工单里已经维护了会话缓存、显存不足回退 CPU、分批去重、超时与结果清洗等适配逻辑。NobodyWho 是另一个基于 llama.cpp 的开源本地推理引擎，提供 Python 包，支持 GGUF 模型、Chat、流式/异步 API、结构化输出采样、上下文管理等能力；需要评估让 Python 的模型调用改用 NobodyWho 是否可行、是否值得。

## 目标

评估 Python 侧模型调用使用 NobodyWho 的可行性与收益，给出是否采用、在哪些环节采用的明确结论与依据，为后续是否迁移提供决策基础。

## 预期范围

### 包含

- 调研 NobodyWho 的 Python 能力与限制：GGUF 模型加载、会话与 KV cache 复用、采样参数（temperature、top_p、top_k、seed 等）、上下文长度、结构化输出、流式与异步、多会话并发、GPU 后端（Vulkan/Metal/CPU）及显存/内存行为。
- 对照现有 `videosub/services/llm.py` 及适配器依赖的行为（会话缓存、显存不足回退 CPU、分批与去重、超时、停用词/推理内容裁剪等），识别可直接替换、需要适配或无法覆盖的部分。
- 核查 Windows 与 macOS 双平台支持（包括 Intel macOS 是否有可用 wheel）、Python 版本要求、安装体积、依赖与许可证、离线运行与本地 GGUF 路径支持、版本维护状态。
- 在代表性 GGUF 模型与任务（清洗、翻译）上做原型对比（输出质量与稳定性、速度、内存/显存占用），记录测试环境与方法。
- 给出结论：采用、部分采用或不采用；如建议采用，说明建议的迁移边界、必须保留的行为与主要风险。

### 不包含

- 未确认采用前不替换现有生产调用路径，不改写主流程。
- 不把 ASR、对齐、翻译打分（CometKiwi）等非 GGUF 文本模型调用纳入本单迁移。
- 不新增模型，不改变用户可见行为与现有依赖的默认安装路径。

## 验收标准

- 工单中记录明确的评估结论及依据，覆盖能力覆盖度、双平台与打包、性能与内存、许可证与维护状态。
- 若建议采用，列出适用的具体环节、可替换范围、需保留的能力与风险；若不采用或只部分采用，说明原因与边界。
- 原型验证（如开展）记录可复现的环境、方法、对比数据与限制，且未改变现有生产行为。

## 关联

- 前置工单：无
- 关联工单：VZS-10（主流程迁移 Rust、模型调用子流程保持 Python）、VZS-24（Python standard check）
- 参考资料：[NobodyWho PyPI](https://pypi.org/project/nobodywho/)、[NobodyWho Python 文档](https://docs.nobodywho.ooo/python/)、[NobodyWho GitHub](https://github.com/nobodywho-ooo/nobodywho)、`videosub/services/llm.py`

## Comments

### deepseek-flash 2026-12-21T14:28:45+08:00

基于 develop@8f7786（tree be2dd9）

按用户 2026-12-21 需求建单：考虑 Python 的模型调用使用 NobodyWho，先记录调研评估需求；未制定计划，未把 NobodyWho 确认为采用方案。
