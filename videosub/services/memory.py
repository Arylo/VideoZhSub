"""服务：翻译记忆库（同一句原文只翻一次，各模型的译文与互评分都存下来）。

表结构（DDL 见 ``videosub/migrations/*.sql``）：
    line     一行原文；``id`` = md5(src_lang|tgt_lang|规范化文本)，原文一样 id 就一样
    tr       某句 × 某引擎 的译文 + CometKiwi 得分；``model_id`` 指向真正干活的模型
    tr_sec   某句 × 某模型 的耗时；和 tr 拆开，因为耗时属于模型不属于引擎
    best     这一行当前最高分的那条译文

为什么 id 是 md5：老库用自增 id + sha1 key，两套编号各说各话；直接用内容算 id，
                    没有「先查再插」的竞态，也不会因为重跑顺序不同得到不同编号。
model_id 记的是适配器 json 里声明的 ``id``（不是从权重算的）：模型换名字、换路径、
                    重下同一份权重，历史译文的归属都不断（见 modelhub/catalog.model_id）。

用途：
    * 重跑/重字幕/换引擎时，已翻过的行直接复用，不再喂模型；
    * 只有「这个模型还没翻过这一行」时才真的调模型，调完补一次打分；
    * 模型之间谁翻得好，由 best/score 直接看出来（也算一种互评）。

位置默认：``<ZHSUB_HOME>/cache/zhsub.db``（和模型表是同一个库，见 services/db_file.py）
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
import time
from pathlib import Path

from ..db.sqlite import Store, connect_readonly
from ..utils import env
from ..utils.util import line_id
from ..utils.util import norm_text as _norm
from . import db_file


def default_path() -> Path:
    """库文件（和模型表同一个）：``<ZHSUB_HOME>/cache/zhsub.db``。"""
    return db_file.path()

def open_readonly(path: str | Path | None = None) -> sqlite3.Connection:
    """只读打开记忆库（统计类工具用；不会建表、不会迁移、不会改分数）。

    只读连接不改库，所以遇到旧结构（`tr` 还没有 `model_id` 列）只能报错让人先跑一次主流程。
    """
    target = Path(path) if path else default_path()
    conn = connect_readonly(target)
    if "model_id" not in {row[1] for row in conn.execute("PRAGMA table_info(tr)")}:
        conn.close()
        raise SystemExit(f"[错误] {target} 还是旧结构（tr 没有 model_id 列）："
                         "先跑一次 zhsub 让它自动迁移（只读工具不改库）")
    return conn

class Memory(Store):
    """翻译记忆库（soft：打不开/坏了都不影响出字幕）。"""

    def __init__(self, path: str | Path | None = None, enabled: bool = True):
        super().__init__(Path(path) if path else default_path(), soft=True)
        if enabled and self.conn is not None:
            try:
                self.db.execute("PRAGMA synchronous=NORMAL")
                self.db.commit()
            except sqlite3.Error:
                self.conn = None
                self.enabled = False
        if not enabled:
            self.close()
            self.enabled = False

    # ── 读 ──────────────────────────────────────────────────────────────────
    def lookup(self, items: list[tuple[str, str, str]]) -> list[dict | None]:
        """items = [(原文, 源语种, 目标语种)] -> 每行的 {engines:{e:{...}}, best:{...}}"""
        out: list[dict | None] = [None] * len(items)
        if not self.conn or not items:
            return out
        ids = [line_id(t, s, d) for t, s, d in items]
        try:
            tr_map, best_map = self._tr_and_best(sorted(set(ids)))
        except sqlite3.Error:
            return out
        for i, lid in enumerate(ids):
            if lid not in tr_map and lid not in best_map:
                continue
            out[i] = {"line_id": lid, "engines": tr_map.get(lid, {}),
                      "best": best_map.get(lid)}
        return out

    def rows_of_models(self) -> list[dict]:
        """model 表的 id → label（显示用；表空、模型没 sync 过就返回空）。"""
        try:
            return self.query("SELECT id, label FROM model WHERE id IS NOT NULL")
        except sqlite3.Error:
            return []

    def _tr_and_best(self, ids: list[str]) -> tuple[dict[str, dict], dict[str, dict]]:
        """一批行的 tr / best 各查一遍（按 id 分批，不随命中数增长而重查）。"""
        tr_map: dict[str, dict[str, dict]] = {}
        best_map: dict[str, dict] = {}
        # 一个参数装完整批 id：`IN (SELECT value FROM json_each(?))` 不用按变量上限分批
        params = (json.dumps(ids),)
        # sec 在 tr_sec 里，显示名在 model 表里（id → label，一张小表全取出来更省事）
        labels = {r["id"]: r["label"] for r in self.rows_of_models()}
        for lid, engine, model_id, text, score, sec in self.db.execute(
                """SELECT t.line_id, t.engine, t.model_id, t.text, t.score, s.sec
                     FROM tr t LEFT JOIN tr_sec s
                       ON s.line_id = t.line_id AND s.model_id = t.model_id
                    WHERE t.line_id IN (SELECT value FROM json_each(?))
                    ORDER BY t.line_id, t.engine""", params):
            tr_map.setdefault(lid, {})[engine] = {
                "text": text, "score": score, "sec": sec,
                "model_id": model_id, "model": labels.get(model_id)}
        for lid, engine, model_id, text, score in self.db.execute(
                """SELECT b.line_id, b.engine, b.model_id, b.text, b.score FROM best b
                    WHERE b.line_id IN (SELECT value FROM json_each(?))
                    ORDER BY b.line_id""", params):
            best_map[lid] = {"engine": engine, "text": text, "score": score,
                             "model_id": model_id}
        return tr_map, best_map

    # ── 写 ──────────────────────────────────────────────────────────────────
    def _line_id(self, src_text: str, src_lang: str, tgt_lang: str) -> str:
        """id 是算出来的，INSERT OR IGNORE 就够（不用「先查再插」）。"""
        lid = line_id(src_text, src_lang, tgt_lang)
        self.db.execute(
            "INSERT OR IGNORE INTO line(id, src_text, src_lang, tgt_lang, created_at) "
            "VALUES (?,?,?,?,?)",
            (lid, _norm(src_text), src_lang, tgt_lang, time.time()))
        return lid

    def save(self, src_text: str, src_lang: str, tgt_lang: str,
             translations: dict[str, dict], best: dict | None) -> None:
        """translations = {engine: {"text","score","sec","model_id"}}；best 同形。"""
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
                lid = self._line_id(src_text, src_lang, tgt_lang)
                for engine, item in keep.items():
                    item = item or {}
                    model_id = item.get("model_id")
                    self.db.execute(
                        # created_at 只在第一次写，后面只前进 updated_at
                        """INSERT INTO tr(line_id, engine, model_id, text, score, created_at,
                                            updated_at) VALUES (?,?,?,?,?,?,?)
                           ON CONFLICT(line_id, engine) DO UPDATE SET
                             text=excluded.text, model_id=excluded.model_id,
                             score=COALESCE(excluded.score, tr.score),
                             updated_at=excluded.updated_at""",
                        (lid, engine, model_id, item.get("text"), item.get("score"), now, now))
                    self._save_sec(lid, model_id, item.get("sec"), now)
                best_text = (best or {}).get("text") or ""
                if best and best_text.strip() and _norm(best_text) != src_norm:
                    self._save_best_row(lid, best, best_text, now)
                written += 1
            self.db.commit()
        except sqlite3.Error:
            with contextlib.suppress(sqlite3.Error):
                self.db.rollback()
            return 0
        return written

    def _save_sec(self, lid: str, model_id: str | None, sec, now: float) -> None:
        """耗时单独一张表（line_id + model_id 关联）；没测到就不写。"""
        if sec is None or not model_id:
            return
        try:
            value = float(sec)
        except (TypeError, ValueError):
            return
        self.db.execute(
            """INSERT INTO tr_sec(line_id, model_id, sec, updated_at) VALUES (?,?,?,?)
               ON CONFLICT(line_id, model_id) DO UPDATE SET
                 sec=excluded.sec, updated_at=excluded.updated_at""",
            (lid, model_id, value, now))

    def _save_best_row(self, lid: str, best: dict, text: str, now: float) -> None:
        self.db.execute(
            """INSERT INTO best(line_id, engine, model_id, text, score, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?) ON CONFLICT(line_id) DO UPDATE SET
                 engine=excluded.engine, model_id=excluded.model_id, text=excluded.text,
                 score=COALESCE(excluded.score, best.score),
                 updated_at=excluded.updated_at
               WHERE COALESCE(excluded.score, -1) >= COALESCE(best.score, -1)""",
            (lid, best.get("engine"), best.get("model_id"), text, best.get("score"), now, now))

    def save_best(self, rows: list[tuple[str, str, str, dict]]) -> int:
        """rows = [(src_text, src_lang, tgt_lang, {engine,model_id,text,score})]，只更新 best。"""
        if not self.conn or not rows:
            return 0
        now = time.time()
        n = 0
        try:
            for src_text, src_lang, tgt_lang, best in rows:
                text = (best or {}).get("text") or ""
                if not text.strip() or _norm(text) == _norm(src_text):
                    continue
                lid = self._line_id(src_text, src_lang, tgt_lang)
                # 只允许「更高分」覆盖，避免某次只开少数引擎时把历史最优挤掉
                self._save_best_row(lid, best or {}, text, now)
                n += 1
            self.db.commit()
        except sqlite3.Error:
            with contextlib.suppress(sqlite3.Error):
                self.db.rollback()
            return 0
        return n

    # ── 补分（旧版单候选行没打分）─────────────────────────────────────
    def missing_scores(self) -> list[dict]:
        if not self.conn:
            return []
        out: list[dict] = []
        try:
            for row in self.db.execute(
                    """SELECT t.line_id, l.src_text, l.src_lang, l.tgt_lang, t.engine, t.text
                         FROM tr t JOIN line l ON l.id = t.line_id
                        WHERE t.score IS NULL ORDER BY t.line_id, t.engine"""):
                out.append({"line_id": row[0], "src_text": row[1], "src_lang": row[2],
                            "tgt_lang": row[3], "engine": row[4], "text": row[5]})
        except sqlite3.Error:
            return []
        return out

    def set_scores(self, items: list[tuple[str, str, float]]) -> int:
        """items = [(line_id, engine, score)]。"""
        if not self.conn or not items:
            return 0
        n = 0
        try:
            for lid, engine, score in items:
                n += self.db.execute(
                    "UPDATE tr SET score=? WHERE line_id=? AND engine=?",
                    (float(score), lid, engine)).rowcount
            self.db.commit()
        except sqlite3.Error:
            with contextlib.suppress(sqlite3.Error):
                self.db.rollback()
            return 0
        return n

    def refresh_best(self, line_ids) -> int:
        """按 tr 里现有分数重算 best（补完分后用）。"""
        if not self.conn or not line_ids:
            return 0
        now = time.time()
        n = 0
        try:
            for lid in set(line_ids):
                row = self.db.execute(
                    """SELECT engine, model_id, text, score FROM tr
                        WHERE line_id=? AND score IS NOT NULL AND TRIM(text)<>''
                        ORDER BY score DESC LIMIT 1""", (lid,)).fetchone()
                if not row:
                    continue
                # 「重算」= 以 tr 里的最高分为准，缺 best 行就补一条（旧写法只 UPDATE，
                # 那些只有 tr 没有 best 的行永远补不上）
                n += self.db.execute(
                    """INSERT INTO best(line_id, engine, model_id, text, score, created_at,
                                        updated_at) VALUES (?,?,?,?,?,?,?)
                       ON CONFLICT(line_id) DO UPDATE SET
                         engine=excluded.engine, model_id=excluded.model_id,
                         text=excluded.text, score=excluded.score,
                         updated_at=excluded.updated_at""",
                    (lid, row[0], row[1], row[2], row[3], now, now)).rowcount
            self.db.commit()
        except sqlite3.Error:
            with contextlib.suppress(sqlite3.Error):
                self.db.rollback()
            return 0
        return n

    # ── 统计 ────────────────────────────────────────────────────────────────
    def stats(self) -> dict:
        out: dict = {"lines": 0, "engines": {}, "unscored": 0, "best_by_engine": {}}
        if not self.conn:
            return out
        try:
            out["lines"] = int(self.db.execute("SELECT COUNT(*) FROM line").fetchone()[0])
            out["unscored"] = int(self.db.execute(
                "SELECT COUNT(*) FROM tr WHERE score IS NULL").fetchone()[0])
            # 耗时在 tr_sec 里，按 (line_id, model_id) 关联回 tr 才知道属于哪个引擎
            secs: dict[str, float] = {}
            for engine, avg in self.db.execute(
                    "SELECT t.engine, AVG(s.sec) FROM tr_sec s "
                    "JOIN tr t ON t.line_id = s.line_id AND t.model_id = s.model_id "
                    "GROUP BY t.engine"):
                secs[engine] = round(avg, 3) if avg else 0.0
            for engine, n, avg in self.db.execute(
                    "SELECT engine, COUNT(*), AVG(score) FROM tr "
                    "GROUP BY engine ORDER BY COUNT(*) DESC"):
                out["engines"][engine] = {"count": int(n),
                                          "avg_score": round(avg, 4) if avg else None,
                                          "avg_sec": secs.get(engine)}
            away = self.db.execute(
                "SELECT engine, COUNT(*) FROM best GROUP BY engine "
                "ORDER BY COUNT(*) DESC").fetchall()
            out["best_by_engine"] = {e: int(c) for e, c in away}
        except sqlite3.Error:
            return out          # 统计读不全就给半空的，不影响主流程
        return out

_CACHE: dict[str, Memory] = {}

def open_memory(cfg: dict) -> Memory | None:
    """按配置开记忆库；enabled=false 或打不开就返回 None（不影响主流程）。"""
    tcfg = cfg.get("translate", {}) or {}
    mcfg = tcfg.get("memory", {})
    if not mcfg.get("enabled", True):
        return None
    path = mcfg.get("db") or str(default_path())
    path = env.expand(str(path))
    if path not in _CACHE:
        _CACHE[path] = Memory(path)
    mem = _CACHE[path]
    return mem if mem.conn else None
