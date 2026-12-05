"""SQLite 基础件：连接（WAL / row_factory）、建表、以及一个薄薄的 Store 基类。

约定：
    * 表结构（DDL）全在 `videosub/migrations/*.sql`，按文件名顺序跑，跑过的记在 `migrations` 表
    * 「怎么用这些表」放 `services/`（memory / models_db），那里的类都继承 Store
    * Store 只负责：连上、建表、关闭、出错时的降级策略（soft）
"""

from __future__ import annotations

import contextlib
import sqlite3
from pathlib import Path

from . import migrate


def connect(path: Path | str, log=None) -> sqlite3.Connection:
    """打开（必要时创建）一个 SQLite 库；建表交给 `migrate.run()`。"""
    db = Path(path)
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db), timeout=30)
    conn.row_factory = sqlite3.Row
    with contextlib.suppress(sqlite3.Error):
        conn.execute("PRAGMA journal_mode=WAL")
    if log:
        log(f"  [db] {db}")
    return conn


def connect_readonly(path: Path | str) -> sqlite3.Connection:
    """只读打开（统计/报表类工具用）：不建表、不迁移、库不存在就报错而不是建空库。"""
    db = Path(path)
    if not db.is_file():
        raise SystemExit(f"[错误] 找不到库文件: {db}")
    conn = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def prepare(path: Path | str, log=None) -> list[str]:
    """把库准备到能用的状态，返回这次真的跑了的迁移名（主管线启动前用）。

    顺序：连上 → 跑掉该跑的迁移 → 再只读核对一遍账本（文件齐全、内容没变）。
    库坏了 / 迁移失败 / 账本对不上 → 抛 SystemExit，让调用方决定怎么提示。
    """
    conn = connect(path, log=log)
    try:
        applied = migrate.run(conn, log=log)
        migrate.check(conn)
        return applied
    finally:
        conn.close()

def size_of(path: Path | str) -> int:
    """库文件（含 -wal / -shm）总大小。"""
    base = Path(path)
    total = 0
    for p in (base, Path(str(base) + "-wal"), Path(str(base) + "-shm")):
        with contextlib.suppress(OSError):
            total += p.stat().st_size
    return total


class Store:
    """一个 SQLite 库的薄包装（services 里两个表都继承它，处理方式保持一致）。

    soft=True 时连接失败不抛异常，只把 self.enabled 置 False —— 记忆库/模型表
    坏掉不该影响出字幕。
    """

    def __init__(self, path: Path | str, *, soft: bool = False, log=None):
        self.path = Path(path)
        self.conn: sqlite3.Connection | None = None
        self.enabled = True
        self.error = ""
        try:
            self.conn = connect(self.path, log=log)
            migrate.run(self.conn, log=log)      # DDL 全在 videosub/migrations/*.sql
        except (Exception, SystemExit) as exc:
            self.error = str(exc)
            self.close()
            self.enabled = False
            if not soft:
                raise

    # ── 基本操作 ───────────────────────────────────────────────────────────
    @property
    def usable(self) -> bool:
        return self.conn is not None

    @property
    def db(self) -> sqlite3.Connection:
        """已打开的连接；soft 模式失败时没有库可写，用之前先看 usable。"""
        if self.conn is None:
            raise RuntimeError(f"{self.path} 未打开")
        return self.conn

    def query(self, sql: str, params: tuple = ()) -> list[dict]:
        if self.conn is None:
            return []
        return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def execute(self, sql: str, params: tuple = ()):
        if self.conn is None:
            return None
        return self.conn.execute(sql, params)

    def executemany(self, sql: str, rows) -> None:
        if self.conn is None:
            return
        self.conn.executemany(sql, rows)

    def commit(self) -> None:
        if self.conn is not None:
            self.conn.commit()

    def close(self) -> None:
        if self.conn is not None:
            try:
                self.conn.close()
            finally:
                self.conn = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()
