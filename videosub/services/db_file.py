"""这个程序只有**一个** SQLite 库：``<ZHSUB_HOME>/cache/zhsub.db``。

四张表（``line`` / ``tr`` / ``best`` / ``model``）都在里面，DDL 见 ``videosub/db/schema``。
文件名只在这里定义一处 —— 别在别处拼 ``"xxx.db"``。
"""

from __future__ import annotations

from pathlib import Path

from ..utils import env

NAME = "zhsub.db"


def path() -> Path:
    """库文件路径（``<ZHSUB_HOME>/cache/zhsub.db``；目录不存在也没关系，连接时会建）。"""
    return env.data_dir("cache") / NAME
