"""纯逻辑工具（不碰盘、不起子进程、不 import 第三方重型库）。

    util.py    日志、时间格式、表格、找 ffprobe/ffmpeg（只找文件不起进程）、output_mode、HF 环境变量
    text.py    语言与文本：FLORES、语种名、简繁、标点、假名擦除、分句、模型输出判定
    audio.py   PCM 切块与识别/对齐的线程数、单块时长
    gguf.py    读 GGUF 头（只读解析，拿架构名/大小给日志用）

第三方程序（ffmpeg / crispasr / llama.cpp）都在 ``videosub/services/``，
流程顺序在 ``videosub/pipelines/``。
"""
