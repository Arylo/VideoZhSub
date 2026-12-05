"""服务：模型表（身份 + 本机状态，拆成两张表）。

分工：
    modelhub/adapters/*.json   唯一真相：支持哪些模型、入库身份（`id`）、禁用原因
    videosub/migrations/*.sql  表结构（库文件 cache/zhsub.db，和翻译记忆库同一个）
    services/models_db.py      这两张表的读写

    model       身份：name（catalog 名）/ id（= json 里声明的 id）/ label / role
    model_file  会变的事实：path / status（ok·disabled·missing）/ bytes / synced_at / is_fast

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

import time
from pathlib import Path

from .. import modelhub
from ..db.sqlite import Store
from ..utils.util import log as _log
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

def _status(meta: dict, found: Path | None) -> str:
    """adapters 声明的状态 + 磁盘实际情况 → ok / disabled / missing。"""
    if meta.get("status", "ok") != "ok":
        return "disabled"
    return "ok" if found else "missing"

class ModelTable(Store):
    """模型表（hard：出错就抛，调用方自己决定要不要兜）。"""

    def __init__(self, path: Path | str | None = None):
        super().__init__(Path(path) if path else db_path(), soft=False)

    # ── 写 ─────────────────────────────────────────────────────────────────
    def sync(self, log=None) -> dict:
        """扫一遍磁盘写库。**不动 is_fast**（那是人工标记）；id 用 json 里声明的那个。"""
        now = time.time()
        ok = missing = 0
        keep = set(modelhub.catalog.MODELS)
        with self.db:
            for name, meta in modelhub.catalog.MODELS.items():
                # 禁用的模型不看盘：resolve 会递归列目录，没必要为它花时间
                disabled = meta.get("status", "ok") != "ok"
                found = None if disabled else modelhub.resolve.resolve(name)
                status = _status(meta, found)
                self.db.execute(
                    """INSERT INTO model (name, id, label, role) VALUES (?, ?, ?, ?)
                       ON CONFLICT(name) DO UPDATE SET
                         id=excluded.id, label=excluded.label, role=excluded.role""",
                    (name, modelhub.catalog.model_id(name), meta["label"],
                     ",".join(meta.get("roles", []))))
                self.db.execute(
                    """INSERT INTO model_file (name, path, status, bytes, synced_at, is_fast)
                       VALUES (?, ?, ?, ?, ?, 0)
                       ON CONFLICT(name) DO UPDATE SET
                         path=excluded.path, status=excluded.status,
                         bytes=excluded.bytes, synced_at=excluded.synced_at""",
                    (name, str(found) if found else None, status,
                     _size(found) if found else None, now))
                if status == "missing":
                    missing += 1
                elif status == "ok":
                    ok += 1
            # adapters/*.json 里删掉的模型不删行：历史译文还存着它的 id（逻辑关联），
            # 删了报表就 join 不出名字。只把本机状态标成 disabled，让它不再被选中。
            for row in self.query("SELECT name FROM model"):
                if row["name"] not in keep:
                    self.db.execute("UPDATE model_file SET status = 'disabled' WHERE name = ?",
                                    (row["name"],))
        stats = {"total": len(modelhub.catalog.MODELS), "found": ok, "missing": missing}
        if log:
            log(f"  [模型表] {stats['total']} 条：找到 {ok}，缺失 {missing} → {self.path}")
        return stats

    def set_fast(self, names: list[str]) -> list[str]:
        """重设快速模式的固定主力（其余清零）。非翻译模型会被拒。"""
        with self.db:
            self.db.execute("UPDATE model_file SET is_fast = 0")
            for name in names:
                cur = self.db.execute(
                    "UPDATE model_file SET is_fast = 1 WHERE name = ? AND status = 'ok' "
                    "AND EXISTS (SELECT 1 FROM model WHERE model.name = model_file.name "
                    "            AND model.role LIKE '%translate%')", (name,))
                if cur.rowcount == 0:
                    _log(f"  [warn] {name}: 不是可用的翻译模型，跳过")
        return self.fast_engines()

    # ── 读 ─────────────────────────────────────────────────────────────────
    def rows(self) -> list[dict]:
        """全部模型（model + model_file 拼平，9 列）。"""
        return self.query(
            "SELECT m.name AS name, m.id AS id, m.label AS label, m.role AS role, "
            "f.path AS path, f.status AS status, f.bytes AS bytes, "
            "f.synced_at AS synced_at, f.is_fast AS is_fast "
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
