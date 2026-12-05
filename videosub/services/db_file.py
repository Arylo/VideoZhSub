"""这个程序只有**一个** SQLite 库：``<ZHSUB_HOME>/cache/zhsub.db``。

七张表（``line`` / ``tr`` / ``tr_sec`` / ``best`` / ``model`` / ``model_file`` / ``migrations``）都在里面，
DDL 见 ``videosub/migrations/*.sql``。
文件名只在这里定义一处 —— 别在别处拼 ``"xxx.db"``。
"""

from __future__ import annotations

from pathlib import Path

from ..db.sqlite import prepare as _prepare
from ..utils import env

NAME = "zhsub.db"


def path() -> Path:
    """库文件路径（``<ZHSUB_HOME>/cache/zhsub.db``；目录不存在也没关系，连接时会建）。"""
    return env.data_dir("cache") / NAME


def prepare(log=None) -> list[str]:
    """主管线启动前把库准备好：迁移跑完 + 账本核对；返回这次真的跑了的迁移名。

    失败（库坏了 / 迁移报错 / 账本和磁盘对不上）就抛 SystemExit，管线不该硬跑下去。
    """
    return _prepare(path(), log=log)
