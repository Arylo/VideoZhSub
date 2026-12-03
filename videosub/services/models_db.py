"""服务：模型表（本机状态快照 + 快速模式的固定主力）。

分工：
    modelhub/adapters/*.json   唯一真相：支持哪些模型、仓库、期望文件名、禁用原因
    services/models_db.py      这张表：本机状态（路径/在不在/多大/何时扫的）+ is_fast
    db/schema/model.py         表结构（库文件 cache/zhsub.db，和翻译记忆库同一个）

表里有 9 列（别再加「repo / files / pattern」那种抄自 JSON 的字段，会漂移）：
    name      模型名，主键            label    显示名
    role      逗号拼接的角色（translate,clean）
    status    ok / disabled           path     本机真实路径（NULL = 缺失）
    exists_   1 = 磁盘上确实存在       bytes    实测大小（目录递归合计）
    synced_at 上次扫描时间             is_fast  1 = 快速模式的固定主力（默认 0）

用法（也可以 python -m videosub.modelhub db sync / list / fast）：

    from videosub.services import models_db
    models_db.sync()              # 扫一遍磁盘写库（不动 is_fast）
    models_db.rows()              # 全部
    models_db.fast_engines()      # 快速模式的固定主力
    models_db.translate_engines() # 标准模式的引擎组合（本机可用 + role 含 translate）
    models_db.clean_engines()     # 参与清洗融合的模型（role 含 clean）
    models_db.set_fast(["hy_mt"]) # 重设（其余清零）
"""

from __future__ import annotations

import time
from pathlib import Path

from .. import modelhub
from ..utils.util import log as _log
from ..db import schema as db_schema
from ..db.sqlite import Store

from . import db_file


def db_path() -> Path:
    """模型表所在的库文件（和翻译记忆库是**同一个** ``cache/zhsub.db``）。"""
    return db_file.path()


def _size(path: Path) -> int:
    """文件大小；目录则是递归合计（模型目录里文件不多，够快）。"""
    try:
        if path.is_file():
            return path.stat().st_size
        return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
    except OSError:
        return 0


class ModelTable(Store):
    """模型表（hard：出错就抛，调用方自己决定要不要兜）。"""

    schema = db_schema.SCHEMA      # 和翻译记忆库共用一个库文件

    def __init__(self, path: Path | str | None = None):
        super().__init__(Path(path) if path else db_path(), soft=False)
        self.migrate([
            # 老库补列：is_fast 默认 0
            "ALTER TABLE model ADD COLUMN is_fast INTEGER NOT NULL DEFAULT 0",
        ])

    # ── 写 ─────────────────────────────────────────────────────────────────
    def sync(self, log=None) -> dict:
        """扫一遍磁盘写库。**不动 is_fast**（那是人工标记）。"""
        now = time.time()
        ok = missing = 0
        keep = set(modelhub.catalog.MODELS)
        with self.conn:
            for name, meta in modelhub.catalog.MODELS.items():
                found = modelhub.resolve.resolve(name)
                size = _size(found) if found else None
                self.conn.execute(
                    """INSERT INTO model (name, label, role, status, path, exists_, bytes, synced_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(name) DO UPDATE SET
                         label=excluded.label, role=excluded.role, status=excluded.status,
                         path=excluded.path, exists_=excluded.exists_,
                         bytes=excluded.bytes, synced_at=excluded.synced_at""",
                    (name, meta["label"], ",".join(meta.get("roles", [])),
                     meta.get("status", "ok"), str(found) if found else None,
                     1 if found else 0, size, now),
                )
                if found:
                    ok += 1
                elif meta.get("status", "ok") == "ok":
                    missing += 1
            # adapters/*.json 里删掉的模型，库里也删掉（一条语句，别逐行 DELETE）
            if keep:
                marks = ",".join("?" * len(keep))
                self.conn.execute(f"DELETE FROM model WHERE name NOT IN ({marks})", tuple(keep))
        stats = {"total": len(modelhub.catalog.MODELS), "found": ok, "missing": missing}
        if log:
            log(f"  [模型表] {stats['total']} 条：找到 {ok}，缺失 {missing} → {self.path}")
        return stats

    def set_fast(self, names: list[str]) -> list[str]:
        """重设快速模式的固定主力（其余清零）。非翻译模型会被拒。"""
        with self.conn:
            self.conn.execute("UPDATE model SET is_fast = 0")
            for name in names:
                cur = self.conn.execute(
                    "UPDATE model SET is_fast = 1 WHERE name = ? AND role LIKE '%translate%' "
                    "AND status = 'ok'", (name,))
                if cur.rowcount == 0:
                    _log(f"  [warn] {name}: 不是可用的翻译模型，跳过")
        return self.fast_engines()

    # ── 读 ─────────────────────────────────────────────────────────────────
    def rows(self, where: str = "", params: tuple = ()) -> list[dict]:
        sql = "SELECT * FROM model"
        if where:
            sql += f" WHERE {where}"
        sql += " ORDER BY role, name"
        return self.query(sql, params)

    def missing(self) -> list[dict]:
        """启用中但磁盘上没有的模型。"""
        return self.rows("status = 'ok' AND exists_ = 0")

    def role_engines(self, role: str) -> list[str]:
        """某个角色下**本机真有文件**的模型，顺序 = 表里的顺序（`rowid`）。"""
        rows = self.query(
            "SELECT name FROM model WHERE role LIKE ? AND exists_ = 1 AND status = 'ok' "
            "ORDER BY rowid", (f"%{role}%",))
        return [r["name"] for r in rows]

    def translate_engines(self) -> list[str]:
        """标准模式的引擎组合：本机可用、role 含 translate。"""
        return self.role_engines("translate")

    def clean_engines(self) -> list[str]:
        """参与清洗融合的模型：本机可用、role 含 clean。"""
        return self.role_engines("clean")

    def fast_engines(self) -> list[str]:
        """快速模式的固定主力：is_fast=1 且 role 含 translate、有模型、没被禁用。"""
        rows = self.query(
            "SELECT name FROM model WHERE is_fast = 1 AND role LIKE '%translate%' "
            "AND exists_ = 1 AND status = 'ok' ORDER BY rowid")
        return [r["name"] for r in rows]

    def fast_missing(self) -> list[str]:
        """标了 is_fast 但现在不可用的（文件没了/被禁用）。"""
        rows = self.query(
            "SELECT name FROM model WHERE is_fast = 1 "
            "AND NOT (role LIKE '%translate%' AND exists_ = 1 AND status = 'ok')")
        return [r["name"] for r in rows]


# ── 模块级便利函数（每次开一个短连接；批量用请直接拿 ModelTable）───────────
def sync(path: Path | str | None = None, log=None) -> dict:
    with ModelTable(path) as table:
        return table.sync(log=log)


def rows(where: str = "", params: tuple = (), path: Path | str | None = None) -> list[dict]:
    with ModelTable(path) as table:
        return table.rows(where, params)


def missing(path: Path | str | None = None) -> list[dict]:
    with ModelTable(path) as table:
        return table.missing()


def fast_engines(path: Path | str | None = None) -> list[str]:
    with ModelTable(path) as table:
        return table.fast_engines()


def translate_engines(path: Path | str | None = None) -> list[str]:
    """翻译引擎列表（标准模式用）。表里查不到（新机器 / 还没 sync）就退回 catalog。"""
    with ModelTable(path) as table:
        names = table.translate_engines()
    if names:
        return names
    from ..modelhub import catalog

    return catalog.translate_engines()


def clean_engines(path: Path | str | None = None) -> list[str]:
    """role 含 clean 且本机可用的模型；表里查不到就退回 catalog。"""
    with ModelTable(path) as table:
        names = table.clean_engines()
    if names:
        return names
    from ..modelhub import catalog

    return catalog.clean_engines()


def set_fast(names: list[str], path: Path | str | None = None) -> list[str]:
    with ModelTable(path) as table:
        return table.set_fast(names)
