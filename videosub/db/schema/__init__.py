"""表结构（DDL）—— 全部四张表都在**一个**库文件里：``<ZHSUB_HOME>/cache/zhsub.db``。

    line.py    翻译记忆库：原文（按 语种+文本 去重）
    tr.py      翻译记忆库：某模型对某行的译文 + 分
    best.py    翻译记忆库：这一行当前最优译文
    model.py   模型表：本机状态快照（含 is_fast）

`SCHEMA` 是四张表拼起来的建表语句（`CREATE TABLE IF NOT EXISTS`，幂等）：
谁先打开库谁建表，`services/memory.py` 与 `services/models_db.py` 用的是同一份。
`VERSION` 是数据格式版本，写进 `PRAGMA user_version`，升过一次就不再跑迁移。

改表结构只改这里，`services/` 里不写 DDL。
"""

from __future__ import annotations

from . import best, line, model, tr

# 一个库装全部表：记忆库（line/tr/best）+ 模型表（model）
SCHEMA = line.SCHEMA + tr.SCHEMA + best.SCHEMA + model.SCHEMA

# 数据格式版本：0 → 2 = tr 补 sec 列，CometKiwi 分数口径 0~1 改成 0~100
VERSION = 2

__all__ = ["SCHEMA", "VERSION", "line", "tr", "best", "model"]
