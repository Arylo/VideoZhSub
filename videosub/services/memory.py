"""服务：翻译记忆库（同一句原文只翻一次，各模型的译文与互评分都存下来）。

表结构：
    line   一行原文（按 语种 + 规范化文本 去重）
    tr     某个模型对某一行的译文 + CometKiwi 得分（新模型来了才算一次分）
    best   这一行当前最高分的那条译文

用途：
    * 重跑/重字幕/换引擎时，已翻过的行直接复用，不再喂模型；
    * 只有「这个模型还没翻过这一行」时才真的调模型，调完补一次打分；
    * 模型之间谁翻得好，由 best/score 直接看出来（也算一种互评）。

位置默认：``%ZHSUB_HOME%\\cache\\zhsub.db``（和模型表是同一个库，见 services/db_file.py）
"""

from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import time
from pathlib import Path

from ..utils import env
from ..db import schema as db_schema
from ..db.sqlite import Store, connect_readonly

from . import db_file

_WS = re.compile(r"\s+")

# 一次 IN (...) 里放多少个 id（SQLite 变量上限远大于此，这里只为了语句别太长）
LOOKUP_CHUNK = 500


def _chunks(items: list, size: int = LOOKUP_CHUNK):
    for start in range(0, len(items), size):
        yield items[start:start + size]


def default_path() -> Path:
    """库文件（和模型表同一个）：``<ZHSUB_HOME>/cache/zhsub.db``。"""
    return db_file.path()


def open_readonly(path: str | Path | None = None) -> sqlite3.Connection:
    """只读打开记忆库（统计类工具用；不会建表、不会迁移、不会改分数）。"""
    return connect_readonly(Path(path) if path else default_path())


def _norm(text: str) -> str:
    return _WS.sub(" ", (text or "").strip())


def make_key(src_text: str, src_lang: str, tgt_lang: str) -> str:
    raw = f"{src_lang}|{tgt_lang}|{_norm(src_text)}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


class Memory(Store):
    """翻译记忆库（soft：打不开/坏了都不影响出字幕）。"""

    schema = db_schema.SCHEMA      # 一个库 = 四张表，谁先打开谁建表

    def __init__(self, path: str | Path | None = None, enabled: bool = True):
        super().__init__(Path(path) if path else default_path(), soft=True)
        if enabled and self.conn is not None:
            try:
                self.conn.execute("PRAGMA synchronous=NORMAL")
                self._migrate()
                self.conn.commit()
            except sqlite3.Error:
                self.conn = None
                self.enabled = False
        if not enabled:
            self.close()
            self.enabled = False

    def _migrate(self) -> None:
        """老库升级（只跑一次：升完就把版本号写进 `PRAGMA user_version`）。

        0 → 2：tr 补 `sec` 列 + 分数口径 0~1 改成 0~100。
        """
        try:
            version = int(self.conn.execute("PRAGMA user_version").fetchone()[0] or 0)
        except sqlite3.Error:
            return
        if version >= db_schema.VERSION:
            return
        try:
            cols = {row[1] for row in self.conn.execute("PRAGMA table_info(tr)")}
            if "sec" not in cols:
                self.conn.execute("ALTER TABLE tr ADD COLUMN sec REAL")
        except sqlite3.Error:
            pass
        try:
            # CometKiwi 原始分 0~1，库里统一存 0~100
            for table in ("tr", "best"):
                self.conn.execute(
                    f"UPDATE {table} SET score = ROUND(score * 100, 4) "
                    f"WHERE score IS NOT NULL AND score <= 1.0")
        except sqlite3.Error:
            pass
        try:                       # PRAGMA 不能参数化；VERSION 是模块常量，不涉及外部输入
            self.conn.execute(f"PRAGMA user_version = {int(db_schema.VERSION)}")
        except sqlite3.Error:
            pass

    # ── 读 ──────────────────────────────────────────────────────────────────
    def lookup(self, items: list[tuple[str, str, str]]) -> list[dict | None]:
        """items = [(原文, 源语种, 目标语种)] -> 每行的 {engines:{e:{text,score,model}}, best:{...}}"""
        out: list[dict | None] = [None] * len(items)
        if not self.conn or not items:
            return out
        keys = [make_key(t, s, d) for t, s, d in items]
        line_ids: dict[str, int] = {}
        try:
            for chunk in _chunks(list(dict.fromkeys(keys))):
                marks = ",".join("?" * len(chunk))
                for key, line_id in self.conn.execute(
                        f"SELECT key, id FROM line WHERE key IN ({marks})", chunk):
                    line_ids[key] = line_id
            tr_map, best_map = self._tr_and_best(sorted(set(line_ids.values())))
        except sqlite3.Error:
            return out

        for i, key in enumerate(keys):
            line_id = line_ids.get(key)
            if line_id is None:
                continue
            out[i] = {"line_id": line_id, "engines": tr_map.get(line_id, {}),
                      "best": best_map.get(line_id)}
        return out

    def _tr_and_best(self, line_ids: list[int]) -> tuple[dict[int, dict], dict[int, dict]]:
        """一批行的 tr / best 各查一遍（按 id 分批，不随命中数增长而重查）。"""
        tr_map: dict[int, dict[str, dict]] = {}
        best_map: dict[int, dict] = {}
        for chunk in _chunks(line_ids):
            marks = ",".join("?" * len(chunk))
            for lid, engine, model, text, score, sec in self.conn.execute(
                    f"SELECT line_id, engine, model, text, score, sec FROM tr "
                    f"WHERE line_id IN ({marks})", chunk):
                tr_map.setdefault(lid, {})[engine] = {
                    "text": text, "score": score, "model": model, "sec": sec}
            for lid, engine, model, text, score in self.conn.execute(
                    f"SELECT line_id, engine, model, text, score FROM best "
                    f"WHERE line_id IN ({marks})", chunk):
                best_map[lid] = {"engine": engine, "model": model, "text": text, "score": score}
        return tr_map, best_map

    # ── 写 ──────────────────────────────────────────────────────────────────
    def _line_id(self, src_text: str, src_lang: str, tgt_lang: str, key: str) -> int:
        cur = self.conn.execute("SELECT id FROM line WHERE key=?", (key,))
        row = cur.fetchone()
        if row:
            return int(row[0])
        cur = self.conn.execute(
            "INSERT INTO line(key, src_text, src_lang, tgt_lang, created_at) VALUES (?,?,?,?,?)",
            (key, _norm(src_text), src_lang, tgt_lang, time.time()))
        return int(cur.lastrowid)

    def save(self, src_text: str, src_lang: str, tgt_lang: str,
             translations: dict[str, dict], best: dict | None) -> None:
        """translations = {engine: {"text","score","model"}}；best = {"engine","text","score","model"}"""
        self.save_many([(src_text, src_lang, tgt_lang, translations, best)])

    def save_many(self, rows: list[tuple[str, str, str, dict[str, dict], dict | None]]) -> int:
        """一批行一次事务写完（每行一个 commit 在长篇上太磨）。

        只存「真的翻出来了」的：空串、跟原文一模一样（等于没翻）一律不写，
        这样它下次仍然会被当成「还没翻」，不会被一个假结果占坑。
        返回实际写入的行数。
        """
        if not self.conn or not rows:
            return 0
        now = time.time()
        written = 0
        try:
            for src_text, src_lang, tgt_lang, translations, best in rows:
                if not translations:
                    continue
                src_norm = _norm(src_text)
                keep: dict[str, dict] = {}
                for engine, item in (translations or {}).items():
                    text = (item or {}).get("text") or ""
                    if not text.strip() or _norm(text) == src_norm:
                        continue
                    keep[engine] = item
                if not keep:
                    continue
                key = make_key(src_text, src_lang, tgt_lang)
                lid = self._line_id(src_text, src_lang, tgt_lang, key)
                for engine, item in keep.items():
                    self.conn.execute(
                        "INSERT INTO tr(line_id, engine, model, text, score, sec, updated_at) "
                        "VALUES (?,?,?,?,?,?,?) ON CONFLICT(line_id, engine) DO UPDATE SET "
                        "text=excluded.text, model=excluded.model, "
                        "score=COALESCE(excluded.score, tr.score), "
                        "sec=COALESCE(excluded.sec, tr.sec), updated_at=excluded.updated_at",
                        (lid, engine, (item or {}).get("model"), item.get("text"),
                         (item or {}).get("score"), (item or {}).get("sec"), now))
                best_text = (best or {}).get("text") or ""
                if best and best_text.strip() and _norm(best_text) != src_norm:
                    self.conn.execute(
                        "INSERT INTO best(line_id, engine, model, text, score, updated_at) "
                        "VALUES (?,?,?,?,?,?) ON CONFLICT(line_id) DO UPDATE SET "
                        "engine=excluded.engine, model=excluded.model, text=excluded.text, "
                        "score=COALESCE(excluded.score, best.score), updated_at=excluded.updated_at "
                        "WHERE COALESCE(excluded.score, -1) >= COALESCE(best.score, -1)",
                        (lid, best.get("engine"), best.get("model"), best_text,
                         best.get("score"), now))
                written += 1
            self.conn.commit()
        except sqlite3.Error:
            try:
                self.conn.rollback()
            except sqlite3.Error:
                pass
            return 0
        return written

    def save_best(self, rows: list[tuple[str, str, str, dict]]) -> int:
        """rows = [(src_text, src_lang, tgt_lang, {engine,model,text,score})]，只更新 best。"""
        if not self.conn or not rows:
            return 0
        now = time.time()
        n = 0
        try:
            for src_text, src_lang, tgt_lang, best in rows:
                text = (best or {}).get("text") or ""
                if not text.strip() or _norm(text) == _norm(src_text):
                    continue
                key = make_key(src_text, src_lang, tgt_lang)
                lid = self._line_id(src_text, src_lang, tgt_lang, key)
                # 只允许「更高分」覆盖，避免某次只开少数引擎时把历史最优挤掉
                self.conn.execute(
                    "INSERT INTO best(line_id, engine, model, text, score, updated_at) "
                    "VALUES (?,?,?,?,?,?) ON CONFLICT(line_id) DO UPDATE SET "
                    "engine=excluded.engine, model=excluded.model, text=excluded.text, "
                    "score=excluded.score, updated_at=excluded.updated_at "
                    "WHERE COALESCE(excluded.score, -1) >= COALESCE(best.score, -1)",
                    (lid, best.get("engine"), best.get("model"), text, best.get("score"), now))
                n += 1
            self.conn.commit()
        except sqlite3.Error:
            try:
                self.conn.rollback()
            except sqlite3.Error:
                pass
            return 0
        return n

    # ── 补分（旧版单候选行没打分）─────────────────────────────────────
    def missing_scores(self) -> list[dict]:
        if not self.conn:
            return []
        out: list[dict] = []
        try:
            for row in self.conn.execute(
                    "SELECT t.line_id, l.src_text, l.src_lang, l.tgt_lang, t.engine, t.text "
                    "FROM tr t JOIN line l ON l.id = t.line_id "
                    "WHERE t.score IS NULL ORDER BY t.line_id, t.engine"):
                out.append({"line_id": row[0], "src_text": row[1], "src_lang": row[2],
                            "tgt_lang": row[3], "engine": row[4], "text": row[5]})
        except sqlite3.Error:
            return []
        return out

    def set_scores(self, items: list[tuple[int, str, float]]) -> int:
        """items = [(line_id, engine, score)]。"""
        if not self.conn or not items:
            return 0
        n = 0
        try:
            for line_id, engine, score in items:
                n += self.conn.execute(
                    "UPDATE tr SET score=? WHERE line_id=? AND engine=?",
                    (float(score), line_id, engine)).rowcount
            self.conn.commit()
        except sqlite3.Error:
            try:
                self.conn.rollback()
            except sqlite3.Error:
                pass
            return 0
        return n

    def refresh_best(self, line_ids) -> int:
        """按 tr 里现有分数重算 best（补完分后用）。"""
        if not self.conn or not line_ids:
            return 0
        now = time.time()
        n = 0
        try:
            for line_id in set(line_ids):
                row = self.conn.execute(
                    "SELECT engine, model, text, score FROM tr "
                    "WHERE line_id=? AND score IS NOT NULL AND TRIM(text)<>'' "
                    "ORDER BY score DESC LIMIT 1", (line_id,)).fetchone()
                if not row:
                    continue
                # 「重算」= 以 tr 里的最高分为准，缺 best 行就补一条（旧写法只 UPDATE，
                # 那些只有 tr 没有 best 的行永远补不上）
                n += self.conn.execute(
                    "INSERT INTO best(line_id, engine, model, text, score, updated_at) "
                    "VALUES (?,?,?,?,?,?) ON CONFLICT(line_id) DO UPDATE SET "
                    "engine=excluded.engine, model=excluded.model, text=excluded.text, "
                    "score=excluded.score, updated_at=excluded.updated_at",
                    (line_id, row[0], row[1], row[2], row[3], now)).rowcount
            self.conn.commit()
        except sqlite3.Error:
            try:
                self.conn.rollback()
            except sqlite3.Error:
                pass
            return 0
        return n

    # ── 统计 ────────────────────────────────────────────────────────────────
    def stats(self) -> dict:
        out = {"lines": 0, "engines": {}, "unscored": 0}
        if not self.conn:
            return out
        try:
            out["lines"] = int(self.conn.execute("SELECT COUNT(*) FROM line").fetchone()[0])
            out["unscored"] = int(self.conn.execute(
                "SELECT COUNT(*) FROM tr WHERE score IS NULL").fetchone()[0])
            for engine, n, avg, sec in self.conn.execute(
                    "SELECT engine, COUNT(*), AVG(score), AVG(sec) FROM tr "
                    "GROUP BY engine ORDER BY COUNT(*) DESC"):
                out["engines"][engine] = {"count": int(n),
                                          "avg_score": round(avg, 4) if avg else None,
                                          "avg_sec": round(sec, 3) if sec else None}
            away = self.conn.execute(
                "SELECT engine, COUNT(*) FROM best GROUP BY engine ORDER BY COUNT(*) DESC").fetchall()
            out["best_by_engine"] = {e: int(c) for e, c in away}
        except sqlite3.Error:
            pass
        return out

_CACHE: dict[str, Memory] = {}


def open_memory(cfg: dict) -> Memory | None:
    """按配置开记忆库；enabled=false 或打不开就返回 None（不影响主流程）。"""
    tcfg = cfg.get("translate", {}) or {}
    mcfg = tcfg.get("memory", {})
    if not mcfg.get("enabled", True):
        return None
    path = mcfg.get("db") or str(default_path())
    path = os.path.expandvars(os.path.expanduser(str(path)))
    if path not in _CACHE:
        _CACHE[path] = Memory(path)
    mem = _CACHE[path]
    return mem if mem.conn else None
