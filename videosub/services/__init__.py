"""与模型无关的运行时：GGUF 会话引擎、音频/设备原语、翻译记忆库、模型表。

模型自己的行为（prompt / 加载 / 解析 / 推理 / 打分）在 ``videosub/modelhub/adapters/``；
流程编排在 ``videosub/pipelines/``。
"""
