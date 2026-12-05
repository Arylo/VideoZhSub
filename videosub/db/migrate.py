"""执行 `videosub/migrations/` 下的迁移（.sql 和 .py，按文件名排序）。

账本在同一个库里：`migrations(name TEXT PRIMARY KEY, sha256 TEXT, created_at REAL)`。

规则：
- 跑过的文件（账本里有、且 sha256 对得上）跳过；**内容变了就报错**，不静默跳过。
- 每个文件一个事务：失败整体回滚、不记账，下次打开重来。
- 先拿写锁（`BEGIN IMMEDIATE`）再复查账本：两个进程同时第一次打开，只有一个真的迁。
- SQL 用 `sqlite3.complete_statement` 分句，在同一事务内执行，不用会隐式提交的 `executescript`。
- `.py` 约定一个 `def up(conn, log=print) -> None:`，判断逻辑写在这里。
"""

from __future__ import annotations

import hashlib
import importlib.util
import re
import sqlite3
import time
from pathlib import Path

MIGRATIONS = Path(__file__).resolve().parent.parent / "migrations"
BOOTSTRAP = "0000_migrations.sql"

# 只认这些字符：文件名来自仓库，不来自用户输入，但别给拼 SQL 的机会
_SAFE_NAME = re.compile(r"[A-Za-z0-9_.-]+")

def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _files(directory: Path | None = None) -> list[Path]:
    """按文件名排序的迁移文件（.sql / .py，忽略 __pycache__ 之类）。"""
    root = directory or MIGRATIONS
    return sorted(p for p in root.iterdir()
                  if p.is_file() and p.suffix in (".sql", ".py")
                  and _SAFE_NAME.fullmatch(p.name))


def _book(conn: sqlite3.Connection) -> dict[str, str]:
    """账本 → {name: sha256}；老库或刚建表时是空 dict。"""
    conn.execute("BEGIN IMMEDIATE")
    try:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'migrations'"
        ).fetchone()
        if not exists:
            path = MIGRATIONS / BOOTSTRAP
            content = path.read_bytes()
            _run_sql(conn, content.decode("utf-8"))
            _record(conn, path, hashlib.sha256(content).hexdigest())
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return {row[0]: row[1] for row in conn.execute("SELECT name, sha256 FROM migrations")}


def _statements(sql: str) -> list[str]:
    """把脚本切成单条语句（executescript 会自己 COMMIT，把调用方的事务搅乱）。"""
    statements = []
    start = 0
    for i, char in enumerate(sql):
        if char == ";" and sqlite3.complete_statement(sql[start:i + 1]):
            statements.append(sql[start:i + 1])
            start = i + 1
    if sql[start:].strip():
        statements.append(sql[start:])
    return statements


def _run_sql(conn: sqlite3.Connection, sql: str) -> None:
    """在调用方的事务里按句执行脚本。

    语句全部来自仓库内的 `videosub/migrations/*.sql`：DDL 无法参数化，文件名还过了
    `_SAFE_NAME` 白名单，不是外部输入。
    """
    for stmt in _statements(sql):
        # pi-lens-ignore: python-sql-injection  （受信的仓库迁移脚本，见上）
        conn.execute(stmt, ())

def _load(path: Path):
    """按路径把迁移文件当模块加载（`.py` 用；文件名以数字开头，不能当包名 import）。"""
    spec = importlib.util.spec_from_file_location(f"_migration_{path.stem}", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"无法加载迁移 {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _quiet(*_args) -> None:
    """log=None 表示别出声（迁移里的 up() 仍要能调）。"""

def _record(conn: sqlite3.Connection, path: Path, sha: str) -> None:
    conn.execute(
        "INSERT INTO migrations (name, sha256, created_at) VALUES (?, ?, ?)",
        (path.name, sha, time.time()))



def status(conn: sqlite3.Connection) -> dict[str, str]:
    """只读返回 {文件名: applied / pending / changed / missing}。"""
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'migrations'"
    ).fetchone()
    done = dict(conn.execute("SELECT name, sha256 FROM migrations")) if exists else {}
    states = {}
    for path in _files():
        if path.name not in done:
            states[path.name] = "pending"
        elif done[path.name] != _sha256(path):
            states[path.name] = "changed"
        else:
            states[path.name] = "applied"
    states.update(dict.fromkeys(sorted(done.keys() - states.keys()), "missing"))
    if BOOTSTRAP not in states:
        raise SystemExit(f"[错误] 找不到迁移文件 {BOOTSTRAP}，请检查代码是否完整。")
    return states

def check(conn: sqlite3.Connection) -> None:
    """账本和磁盘上的迁移必须逐一对应、SHA 一致；否则报 SystemExit。"""
    failed = [f"{name} ({state})" for name, state in status(conn).items() if state != "applied"]
    if failed:
        raise SystemExit("[错误] 迁移未就绪：" + "、".join(failed))

def _apply(conn: sqlite3.Connection, path: Path, sha: str, log) -> bool:
    """锁内复查 + 执行一个迁移。返回是否真的跑了（别人已经跑过就 False）。"""
    # 写锁先到手，再问「跑过没有」：并发第一次打开时，后到的那个在这里等锁，
    # 拿到锁时账本已经被前一个写好了，于是干净地跳过。
    conn.execute("BEGIN IMMEDIATE")
    try:
        done = conn.execute("SELECT sha256 FROM migrations WHERE name = ?",
                            (path.name,)).fetchone()
        if done:
            if done[0] != sha:
                raise RuntimeError(f"迁移 {path.name} 的内容和记账时不一致；"
                                   "请恢复原文件，结构变更另加迁移")
            conn.rollback()
            return False
        if path.suffix == ".sql":
            _run_sql(conn, path.read_text(encoding="utf-8"))
        else:
            _load(path).up(conn, log or _quiet)
        _record(conn, path, sha)
        conn.commit()
        return True
    except BaseException:
        conn.rollback()
        raise


def run(conn: sqlite3.Connection, log=None, directory: Path | None = None) -> list[str]:
    """把没跑过的迁移按序跑完，返回这次真的跑了的文件名（下一台机器第二次打开就是 []）。"""
    done = _book(conn)
    files = _files(directory)
    todo = []
    for path in files:
        sha = _sha256(path)
        if path.name not in done:
            todo.append((path, sha))
            continue
        if done[path.name] != sha:
            raise SystemExit(
                f"[错误] 迁移 {path.name} 的内容和记账时不一致：\n"
                f"  记账 {done[path.name][:12]}…  现在 {sha[:12]}…\n"
                "  已经跑过的迁移不能改（改了不会重跑，结构也就对不上）。\n"
                "  请恢复已记账的原文件；结构变更另加迁移，不要删除库或账本记录。")
    names = {path.name for path in files}
    for name in sorted(set(done) - names):
        if name != BOOTSTRAP:
            raise SystemExit(
                f"[错误] 账本里有 {name}，磁盘上却没有这个文件：\n"
                "  库是这个项目更早的版本建的，现在的迁移集合解释不了它。\n"
                "  请恢复对应迁移文件，或使用与账本匹配的代码版本；不要删除库或账本记录。")

    applied = []
    for path, sha in todo:
        try:
            if _apply(conn, path, sha, log):
                applied.append(path.name)
                if log:
                    log(f"  [迁移] {path.name}")
        except (Exception, SystemExit) as exc:
            raise SystemExit(f"[错误] 迁移 {path.name} 失败：{exc}") from exc
    return applied
