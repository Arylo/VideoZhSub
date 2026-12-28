"""服务：模型表（身份 + 本机状态，拆成两张表）。

分工：
    modelhub/adapters/*.json   唯一真相：支持哪些模型、入库身份（`id`）、禁用原因
    videosub/migrations/*.sql  表结构（库文件 cache/zhsub.db，和翻译记忆库同一个）
    services/models_db.py      这两张表的读写

    model       身份：id（= json 里声明的 id，主键）/ name（catalog 名，唯一）/ label / role
    model_file  本机状态：ok / pending / error / disabled / missing；路径、大小与时间

model id 写在适配器 json 里（`catalog.model_id`），**不是**从权重文件算的：
换名字、换路径、重下同一个模型都不会让历史译文的归属断掉，也不用读几个 G 的 gguf。
`tr` / `tr_sec` / `best` 都只引用它。

用法（也可以 python -m videosub.modelhub db sync / list / fast）：

    from videosub.services import models_db
    models_db.sync()              # 扫一遍磁盘写库（不动 is_fast）
    models_db.rows()              # 全部（model + model_file 拼平）
    models_db.fast_engines()      # 快速模式的固定主力
    models_db.translate_engines() # 标准模式的引擎组合（本机可用 + role 含 translate）
    models_db.clean_engines()     # 参与清洗融合的模型（role 含 clean）
    models_db.set_fast(["hy_mt"]) # 重设（其余清零）
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from .. import modelhub
from ..db.sqlite import Store
from ..utils.log import get_logger
from . import db_file

log = get_logger("模型")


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

def _status(meta: dict, found: Path | None, old: dict | None, size: int | None) -> str:
    """扫描只确认文件事实，不能把未体检或失败的文件提升为 ok。"""
    if meta.get("status", "ok") != "ok":
        return "disabled"
    if old and old["status"] == "disabled":
        return "pending"
    if found is None:
        return "missing"
    if (old and old["path"] == str(found) and old["bytes"] == size
            and old["status"] in ("ok", "pending", "error")):
        return old["status"]
    return "pending"

class ModelTable(Store):
    """模型表（hard：出错就抛，调用方自己决定要不要兜）。"""

    def __init__(self, path: Path | str | None = None):
        super().__init__(Path(path) if path else db_path(), soft=False)

    # ── 写 ─────────────────────────────────────────────────────────────────
    def sync(self, log=None) -> dict:
        """扫一遍磁盘写库。**不动 is_fast**（那是人工标记）；id 用 json 里声明的那个。"""
        found_count = missing = 0
        keep = set(modelhub.catalog.MODELS)
        with self.db:
            self.db.execute("UPDATE model_file SET status=status WHERE 0")
            now = time.time()
            for name, meta in modelhub.catalog.MODELS.items():
                # 禁用的模型不看盘：resolve 会递归列目录，没必要为它花时间
                disabled = meta.get("status", "ok") != "ok"
                found = None if disabled else modelhub.resolve.resolve(name)
                size = _size(found) if found else None
                old_row = self.db.execute(
                    "SELECT path, status, bytes FROM model_file WHERE name=?", (name,)).fetchone()
                old = dict(old_row) if old_row is not None else None
                status = _status(meta, found, old, size)
                self.db.execute(
                    """INSERT INTO model (id, name, label, role, updated_at) VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(id) DO UPDATE SET
                         name=excluded.name, label=excluded.label, role=excluded.role,
                         updated_at=CASE WHEN model.name IS NOT excluded.name
                           OR model.label IS NOT excluded.label
                           OR model.role IS NOT excluded.role
                         THEN excluded.updated_at ELSE model.updated_at END""",
                     (modelhub.catalog.model_id(name), name, meta["label"],
                      ",".join(meta.get("roles", [])), now))
                self.db.execute(
                    """INSERT INTO model_file
                         (name, path, status, bytes, synced_at, is_fast, created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?, 0, ?, ?)
                       ON CONFLICT(name) DO UPDATE SET
                          path=excluded.path, status=excluded.status,
                          bytes=excluded.bytes, synced_at=excluded.synced_at,
                          updated_at=CASE WHEN model_file.path IS NOT excluded.path
                            OR model_file.status IS NOT excluded.status
                            OR model_file.bytes IS NOT excluded.bytes
                          THEN excluded.updated_at ELSE model_file.updated_at END""",
                     (name, str(found) if found else None, status,
                      size, now, now, now))
                if status == "missing":
                    missing += 1
                if found is not None:
                    found_count += 1
            # adapters/*.json 里删掉的模型不删行：历史译文还存着它的 id（逻辑关联），
            # 删了报表就 join 不出名字。只把本机状态标成 disabled，让它不再被选中。
            for row in self.query("SELECT name FROM model"):
                if row["name"] not in keep:
                    self.db.execute(
                        "UPDATE model_file SET status='disabled', updated_at=? "
                        "WHERE name=? AND status <> 'disabled'", (now, row["name"]))
        stats = {"total": len(modelhub.catalog.MODELS), "found": found_count, "missing": missing}
        if log:
            log.info(f"模型表 {stats['total']} 条：找到 {found_count}，缺失 {missing} → {self.path}")
        return stats

    def set_fast(self, names: list[str]) -> list[str]:
        """重设快速模式的固定主力（其余清零）。非翻译模型会被拒。"""
        with self.db:
            selected = {modelhub.catalog.canonical(name) or name for name in names}
            available = set(self.translate_engines())
            for name in selected - available:
                log.warn(f"{name}: 不是可用的翻译模型，跳过")
            selected &= available
            now = time.time()
            self.db.execute(
                """UPDATE model_file SET is_fast=0, updated_at=? WHERE is_fast <> 0
                   AND name NOT IN (SELECT value FROM json_each(?))""",
                (now, json.dumps(sorted(selected))))
            for name in selected:
                self.db.execute(
                    "UPDATE model_file SET is_fast=1, updated_at=? WHERE name=? AND is_fast <> 1",
                    (now, name))
        return self.fast_engines()

    def record_check(self, name: str, status: str, *, expected_path: str | None = None,
                     expected_updated_at: float | None = None,
                     expected_bytes: int | None = None) -> None:
        """只记录本机体检结果；停用模型须先经扫描恢复 pending，不能直接改 ok。"""
        if status not in ("ok", "error", "missing"):
            raise ValueError(f"无效的体检状态: {status}")
        name = modelhub.catalog.canonical(name) or name
        with self.db:
            self.db.execute("UPDATE model_file SET status=status WHERE 0")
            row = self.db.execute("SELECT * FROM model_file WHERE name=?", (name,)).fetchone()
            meta = modelhub.catalog.meta(name)
            if row is None or meta is None:
                raise ValueError(f"{name}: 模型尚未扫描入库")
            if row["status"] == "disabled" or meta.get("status", "ok") != "ok":
                raise ValueError(f"{name}: 模型已停用，须先恢复 pending 再体检")
            if expected_updated_at is not None and row["updated_at"] != expected_updated_at:
                raise ValueError(f"{name}: 体检期间本机状态已变化，请重新体检")
            if expected_bytes is not None and row["bytes"] != expected_bytes:
                raise ValueError(f"{name}: 体检期间模型大小已变化，请重新体检")
            found = modelhub.resolve.resolve(name)
            path = str(found) if found else None
            size = _size(found) if found else None
            if status != "missing" and (path is None or path != row["path"]
                    or size != row["bytes"] or (expected_path is not None and path != str(expected_path))):
                raise ValueError(f"{name}: 体检期间模型文件已变化，请重新扫描并体检")
            if status == "missing" and found is not None:
                raise ValueError(f"{name}: 模型文件仍存在，不能记录为 missing")
            self.db.execute(
                """UPDATE model_file SET status=?, path=?, bytes=?, updated_at=?
                   WHERE name=? AND (status IS NOT ? OR path IS NOT ? OR bytes IS NOT ?)""",
                (status, path, size, time.time(), name, status, path, size))

    def check_engines(self) -> list[str]:
        """体检可选择未检/失败/缺失的翻译模型；停用模型不可直接体检启用。"""
        return [r["name"] for r in self.query(
            """SELECT m.name FROM model m JOIN model_file f ON f.name=m.name
               WHERE m.role LIKE '%translate%' AND f.status IN ('ok','pending','error','missing')
               ORDER BY m.rowid""")]

    # ── 读 ─────────────────────────────────────────────────────────────────
    def rows(self) -> list[dict]:
        """全部模型（身份与本机状态拼平，包含创建及变更时间）。"""
        return self.query(
            "SELECT m.name AS name, m.id AS id, m.label AS label, m.role AS role, "
            "f.path AS path, f.status AS status, f.bytes AS bytes, "
            "f.synced_at AS synced_at, f.is_fast AS is_fast, "
            "f.created_at AS created_at, f.updated_at AS updated_at "
            "FROM model m JOIN model_file f ON f.name = m.name ORDER BY m.role, m.name")

    def missing(self) -> list[dict]:
        """启用中但磁盘上没有的模型。"""
        return [r for r in self.rows() if r["status"] == "missing"]

    def role_engines(self, role: str) -> list[str]:
        """某个角色下**本机真有文件**的模型，顺序 = 表里的顺序（`rowid`）。"""
        rows = self.query(
            "SELECT m.name AS name FROM model m JOIN model_file f ON f.name = m.name "
            "WHERE m.role LIKE ? AND f.status = 'ok' AND f.path IS NOT NULL ORDER BY m.rowid",
            (f"%{role}%",))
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
            "SELECT m.name AS name FROM model m JOIN model_file f ON f.name = m.name "
            "WHERE f.is_fast = 1 AND m.role LIKE '%translate%' AND f.status = 'ok' "
            "AND f.path IS NOT NULL ORDER BY m.rowid")
        return [r["name"] for r in rows]

    def fast_missing(self) -> list[str]:
        """标了 is_fast 但现在不可用的（文件没了/被禁用）。"""
        rows = self.query(
            "SELECT m.name AS name FROM model m JOIN model_file f ON f.name = m.name "
            "WHERE f.is_fast = 1 AND NOT (m.role LIKE '%translate%' AND f.status = 'ok' "
            "AND f.path IS NOT NULL) ORDER BY m.rowid")
        return [r["name"] for r in rows]

# ── 模块级便利函数（每次开一个短连接；批量用请直接拿 ModelTable）───────────
def sync(path: Path | str | None = None, log=None) -> dict:
    with ModelTable(path) as table:
        return table.sync(log=log)

def rows(path: Path | str | None = None) -> list[dict]:
    with ModelTable(path) as table:
        return table.rows()

def missing(path: Path | str | None = None) -> list[dict]:
    with ModelTable(path) as table:
        return table.missing()

def fast_engines(path: Path | str | None = None) -> list[str]:
    with ModelTable(path) as table:
        return table.fast_engines()

def translate_engines(path: Path | str | None = None) -> list[str]:
    """模型表里本机可用、role 含 translate 的引擎（标准模式用）。"""
    with ModelTable(path) as table:
        return table.translate_engines()

def clean_engines(path: Path | str | None = None) -> list[str]:
    """模型表里本机可用、role 含 clean 的引擎。"""
    with ModelTable(path) as table:
        return table.clean_engines()

def set_fast(names: list[str], path: Path | str | None = None) -> list[str]:
    with ModelTable(path) as table:
        return table.set_fast(names)

def check_engines(path: Path | str | None = None) -> list[str]:
    with ModelTable(path) as table:
        return table.check_engines()

def record_check(name: str, status: str, *, expected_path: str | None = None,
                 expected_updated_at: float | None = None,
                 expected_bytes: int | None = None,
                 path: Path | str | None = None) -> None:
    with ModelTable(path) as table:
        table.record_check(name, status, expected_path=expected_path,
                           expected_updated_at=expected_updated_at, expected_bytes=expected_bytes)
