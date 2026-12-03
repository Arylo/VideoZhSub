"""视频 → 中文字幕（video-zh-sub）。

分层（上层依赖下层，不反向）：
    utils/      纯逻辑：env（.env/数据目录）/ util / text / audio / gguf
    services/   第三方与 IO：media(ffmpeg) / asr(crispasr) / llm(会话) / files / subtitles / memory / models_db
    db/         SQLite：连接 + schema
    modelhub/   模型清单与参数：catalog / resolve / fetch / params / fingerprint + adapters/（每个模型的行为）
    pipelines/  流程编排：main(run) / report / asr / clean / translate / scoring / standard / fast / steps
    （入口与命令行参数在仓库根的 cli/：cli/zhsub.py + cli/zhsub.args.py）
"""

__version__ = "0.2.0"
