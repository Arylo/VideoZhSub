"""服务：翻译记忆库（同一句原文只翻一次，各模型的译文与互评分都存下来）。

表结构（DDL 见 ``videosub/migrations/*.sql``）：
    line     一行原文；``id`` = md5(src_lang|tgt_lang|规范化文本)，原文一样 id 就一样
    tr       某句 × 某引擎 的译文 + CometKiwi 得分；``model_id`` 指向真正干活的模型
    tr_sec   某句 × 某模型 的耗时；和 tr 拆开，因为耗时属于模型不属于引擎
    best     这一行当前最高分的那条译文

原文 id 按语种和规范化文本计算，同内容编号稳定，插入使用 INSERT OR IGNORE。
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
import math
import sqlite3
import time
from pathlib import Path

from ..db.sqlite import Store, connect_readonly
from ..utils import env
from ..utils.log import get_logger
from ..utils.text import valid_language, valid_translation
from ..utils.util import line_id
from ..utils.util import norm_text as _norm
from . import db_file

log = get_logger("记忆")


def valid_score(value) -> float | None:
    """只接受有限且在 [0, 100] 内的数值；布尔值、字符串和非有限数都不算分。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        score = float(value)
    except (OverflowError, TypeError, ValueError):
        return None
    if not math.isfinite(score) or not 0.0 <= score <= 100.0:
        return None
    return score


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
        raise SystemExit(f"{target} 还是旧结构（tr 没有 model_id 列）："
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
        # 远端同步的运行期状态（不落库）。只有启动拉取完整成功才允许 push。
        self.transport_ok = False
        self.tr_written = False
        self.push_failed = False
        self.quota_exceeded = False
        self.quota_notice_shown = False
        self.sync_conflicts: dict[str, dict[str, str]] = {}
        self.sync_deferred: set[tuple[str, str]] = set()

    # ── 读 ──────────────────────────────────────────────────────────────────
    def lookup(self, items: list[tuple[str, str, str]]) -> list[dict | None]:
        """items = [(原文, 源语种, 目标语种)] -> 每行的 {models:{model_id:{...}}, best:{...}}

        译文身份是 model_id，不是请求的引擎名：engine 只是展示列，允许不同名字
        指向同一模型（或历史错归行后改正）；同名的不同模型则必须各存各的。
        """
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
            out[i] = {"line_id": lid, "models": tr_map.get(lid, {}),
                      "best": best_map.get(lid)}
        return out

    def rows_of_models(self) -> list[dict]:
        """model 表的 id → label（显示用；表空、模型没 sync 过就返回空）。"""
        try:
            return self.query("SELECT id, label FROM model")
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
                    ORDER BY t.line_id, t.model_id""", params):
            tr_map.setdefault(lid, {})[model_id] = {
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

        只存「真的翻出来且有评分」的：空白、纯符号、同原文或缺评分一律不写，
        这样它下次仍然会被当成「还没翻」，不会被一个假结果占坑。
        返回实际写入的行数。
        """
        if not self.conn or not rows:
            return 0
        now = time.time()
        written = 0
        try:
            for src_text, src_lang, tgt_lang, translations, best in rows:
                if (not translations or not valid_translation(src_text)
                        or not valid_language(src_lang) or not valid_language(tgt_lang)):
                    continue
                src_norm = _norm(src_text)
                keep: dict[str, dict] = {}
                for engine, item in (translations or {}).items():
                    item = item or {}
                    text = item.get("text") or ""
                    score = valid_score(item.get("score"))
                    if not valid_translation(text) or _norm(text) == src_norm or score is None:
                        continue
                    keep[engine] = {**item, "score": score}
                if not keep:
                    continue
                lid = self._line_id(src_text, src_lang, tgt_lang)
                for engine, item in keep.items():
                    item = item or {}
                    model_id = item.get("model_id")
                    if not model_id or not str(model_id).strip():
                        # 新主键需要真实模型；认不回来的旧数据不能进待推集合。
                        continue
                    model_id = str(model_id)
                    self.db.execute(
                        # 只有实质变化才前进 updated_at 并把 rev 清成待推；
                        # 同内容重放不改变编号。created_at 始终保留第一次的值。
                        """INSERT INTO tr(line_id, engine, model_id, text, score, created_at,
                                            updated_at) VALUES (?,?,?,?,?,?,?)
                           ON CONFLICT(line_id, model_id) DO UPDATE SET
                             engine=excluded.engine, text=excluded.text,
                             score=excluded.score,
                             updated_at=excluded.updated_at, rev=NULL
                           WHERE tr.engine IS NOT excluded.engine
                              OR tr.text IS NOT excluded.text
                              OR tr.score IS NOT excluded.score""",
                        (lid, engine, model_id, item.get("text"), item.get("score"), now, now))
                    self._save_sec(lid, model_id, item.get("sec"), now)
                best_text = (best or {}).get("text") or ""
                if best and valid_translation(best_text) and _norm(best_text) != src_norm:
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

    def _save_best_row(self, lid: str, best: dict, text: str, now: float) -> int:
        score = valid_score(best.get("score"))
        if score is None or not valid_translation(text):
            return 0
        current = self.best_row(lid)
        current_score = valid_score(current.get("score")) if current is not None else None
        if (current_score is not None and valid_translation(current.get("text"))
                and current_score >= score):
            return 0
        return self.db.execute(
            """INSERT INTO best(line_id, engine, model_id, text, score, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?) ON CONFLICT(line_id) DO UPDATE SET
                 engine=excluded.engine, model_id=excluded.model_id, text=excluded.text,
                 score=excluded.score,
                 updated_at=excluded.updated_at, rev=NULL""",
            (lid, best.get("engine"), best.get("model_id"), text, score, now, now)).rowcount

    def save_best(self, rows: list[tuple[str, str, str, dict]]) -> int:
        """rows = [(src_text, src_lang, tgt_lang, {engine,model_id,text,score})]，只更新 best。"""
        if not self.conn or not rows:
            return 0
        now = time.time()
        n = 0
        try:
            for src_text, src_lang, tgt_lang, best in rows:
                if (not valid_translation(src_text)
                        or not valid_language(src_lang) or not valid_language(tgt_lang)):
                    continue
                best = best or {}
                text = best.get("text") or ""
                if (not valid_translation(text) or _norm(text) == _norm(src_text)
                        or valid_score(best.get("score")) is None):
                    continue
                lid = self._line_id(src_text, src_lang, tgt_lang)
                # 与 best 管线同一规则：有效的当前最佳同分或更高都保留，
                # 当前无效时允许由有效候选替换；不能按 >= 把同分远端最佳换掉。
                n += self._save_best_row(lid, best or {}, text, now)
            self.db.commit()
        except sqlite3.Error:
            with contextlib.suppress(sqlite3.Error):
                self.db.rollback()
            return 0
        return n

    # ── 无效评分的查询与补分写回 ─────────────────────────────────────
    def missing_scores_for(self, items: list[dict]) -> list[dict]:
        """只取仍与提交快照一致、待推且评分无效（缺失、非数值、非有限或越界）的译文。"""
        if not self.conn or not items:
            return []
        try:
            rows = self.query(
                """SELECT DISTINCT t.line_id, t.model_id, t.text, t.updated_at, l.src_text
                     FROM tr t JOIN line l ON l.id = t.line_id
                     JOIN json_each(?) j
                       ON t.line_id = json_extract(j.value, '$.line_id')
                      AND t.model_id = json_extract(j.value, '$.model_id')
                      AND t.text IS json_extract(j.value, '$.text')
                      AND t.updated_at IS json_extract(j.value, '$.updated_at')
                    WHERE NOT (typeof(t.score) IN ('integer', 'real')
                               AND t.score >= 0 AND t.score <= 100)
                      AND t.rev IS NULL""", (json.dumps(items),))
            return [row for row in rows if valid_translation(row["text"])]
        except sqlite3.Error as exc:
            log.warn(f"读取待补分译文失败，本轮跳过补分: {exc}")
            return []

    def set_rejected_scores(self, items: list[tuple[dict, float]]) -> list[str]:
        """按快照 CAS 补分，返回每条成功写入的 line_id（可重复）。"""
        if not self.conn or not items:
            return []
        written: list[str] = []
        now = time.time()
        try:
            with self.conn:
                for item, score in items:
                    score = valid_score(score)
                    if score is None or not valid_translation(item.get("text")):
                        continue
                    changed = self.db.execute(
                        """UPDATE tr SET score=?, updated_at=?, rev=NULL
                            WHERE line_id=? AND model_id=? AND text IS ?
                              AND updated_at IS ?
                              AND NOT (typeof(score) IN ('integer', 'real')
                                       AND score >= 0 AND score <= 100)
                              AND rev IS NULL""",
                        (score, now, item["line_id"], item["model_id"],
                         item["text"], item["updated_at"])).rowcount
                    if changed:
                        written.append(item["line_id"])
        except sqlite3.Error as exc:
            log.warn(f"写入补分失败，本轮保留待补分译文: {exc}")
            return []
        return written

    def missing_scores(self) -> list[dict]:
        if not self.conn:
            return []
        out: list[dict] = []
        try:
            for row in self.db.execute(
                    """SELECT t.line_id, l.src_text, l.src_lang, l.tgt_lang,
                              t.engine, t.model_id, t.text
                         FROM tr t JOIN line l ON l.id = t.line_id
                        WHERE NOT (typeof(t.score) IN ('integer', 'real')
                                   AND t.score >= 0 AND t.score <= 100)
                        ORDER BY t.line_id, t.engine"""):
                if not valid_translation(row[6]):
                    continue
                out.append({"line_id": row[0], "src_text": row[1], "src_lang": row[2],
                            "tgt_lang": row[3], "engine": row[4],
                            "model_id": row[5], "text": row[6]})
        except sqlite3.Error:
            return []
        return out

    def set_scores(self, items: list[tuple[str, str, float]]) -> int:
        """items = [(line_id, model_id, score)]；按译文唯一键写回。"""
        if not self.conn or not items:
            return 0
        n = 0
        try:
            for lid, model_id, score in items:
                score = valid_score(score)
                if score is None:
                    continue
                current = self.db.execute(
                    "SELECT text FROM tr WHERE line_id=? AND model_id=?",
                    (lid, model_id)).fetchone()
                if current is None or not valid_translation(current[0]):
                    continue
                n += self.db.execute(
                    "UPDATE tr SET score=?, updated_at=?, rev=NULL "
                    "WHERE line_id=? AND model_id=? AND text IS ? AND score IS NOT ?",
                    (score, time.time(), lid, model_id, current[0], score)).rowcount
            self.db.commit()
        except sqlite3.Error:
            with contextlib.suppress(sqlite3.Error):
                self.db.rollback()
            return 0
        return n

    # ── 本地 best 重算用到的数据原语（择优时机与规则在 pipelines/best.py）────────
    def purge_rejected_lines(self, items: list[dict]) -> list[str]:
        """按提交快照删除仍无效且待推的 line，并一并删除其全部译文、耗时与 best。"""
        if self.conn is None or not items:
            return []
        try:
            with self.conn:
                # 先拿写锁，避免复核与级联删除之间插入该行的新译文。
                self.db.execute("UPDATE line SET rev=rev WHERE 0")
                rows = self.query(
                    """SELECT DISTINCT l.id, l.src_text, l.src_lang, l.tgt_lang
                         FROM line l JOIN json_each(?) j
                           ON l.id = json_extract(j.value, '$.id')
                          AND l.src_text IS json_extract(j.value, '$.src_text')
                          AND l.src_lang IS json_extract(j.value, '$.src_lang')
                          AND l.tgt_lang IS json_extract(j.value, '$.tgt_lang')
                          AND l.created_at IS json_extract(j.value, '$.created_at')
                        WHERE l.rev IS NULL""", (json.dumps(items),))
                ids = [row["id"] for row in rows
                       if not valid_translation(row["src_text"])
                       or not valid_language(row["src_lang"])
                       or not valid_language(row["tgt_lang"])]
                if not ids:
                    return []
                params = (json.dumps(ids),)
                for table in ("best", "tr_sec", "tr", "line"):
                    key = "id" if table == "line" else "line_id"
                    self.db.execute(
                        f"DELETE FROM {table} WHERE {key} IN (SELECT value FROM json_each(?))",
                        params)
            for pending in self.sync_conflicts.values():
                for lid in ids:
                    pending.pop(lid, None)
            self.sync_conflicts = {source: pending for source, pending in self.sync_conflicts.items()
                                   if pending}
            return sorted(ids)
        except sqlite3.Error as exc:
            log.warn(f"清理被拒收的原文失败，保持原样: {exc}")
            return []

    def purge_invalid_translations(self, items: list[dict] | None = None) -> list[str]:
        """事务删除无效 tr 及对应耗时；定点清理只删除仍匹配提交快照的待推行。"""
        if self.conn is None or items == []:
            return []
        try:
            with self.conn:
                # 先拿写锁再读快照，防止关联耗时删除与 tr 删除之间出现新译文。
                self.db.execute("UPDATE tr SET text=text WHERE 0")
                if items is None:
                    rows = self.query("SELECT line_id, model_id, text FROM tr")
                else:
                    rows = self.query(
                        """SELECT DISTINCT t.line_id, t.model_id, t.text FROM tr t
                             JOIN json_each(?) j
                               ON t.line_id=json_extract(j.value, '$.line_id')
                              AND t.model_id=json_extract(j.value, '$.model_id')
                              AND t.text IS json_extract(j.value, '$.text')
                              AND t.updated_at IS json_extract(j.value, '$.updated_at')
                             WHERE t.rev IS NULL""", (json.dumps(items),))
                keys = [[row["line_id"], row["model_id"]] for row in rows
                        if not valid_translation(row["text"])]
                if not keys:
                    return []
                params = (json.dumps(keys),)
                for table in ("tr_sec", "tr"):
                    self.db.execute(
                        f"""DELETE FROM {table} WHERE (line_id, model_id) IN
                            (SELECT json_extract(value, '$[0]'),
                                    json_extract(value, '$[1]') FROM json_each(?))""", params)
            return sorted({key[0] for key in keys})
        except sqlite3.Error as exc:
            log.warn(f"清理无效译文失败，保持原样: {exc}")
            return []

    def reset_invalid_scores(self) -> tuple[int, list[str]]:
        """把无效译文分改成待补分的 NULL，并返回需要重算 best 的行。

        已经是「无分且不待推」的行不重复改时间；无效的 best 只报告行号，
        由 best 管线决定换成有效候选还是删除。
        """
        if not self.conn:
            return 0, []
        now = time.time()
        try:
            with self.conn:
                invalid = ("NOT (typeof(score) IN ('integer', 'real') "
                           "AND score >= 0 AND score <= 100)")
                dirty_tr = self.db.execute(
                    f"SELECT DISTINCT line_id FROM tr WHERE {invalid} "
                    "AND (score IS NOT NULL OR rev IS NOT NULL)").fetchall()
                lines = {str(row[0]) for row in dirty_tr}
                changed = self.db.execute(
                    f"UPDATE tr SET score=NULL, rev=NULL, updated_at=? WHERE {invalid} "
                    "AND (score IS NOT NULL OR rev IS NOT NULL)", (now,)).rowcount
                # SQLite 无内置 Unicode 文字/数字类别判定，逐行用统一规则
                # 识别汉字、日文假名、各语种字母及数字，不限英文。
                for row in self.db.execute("SELECT line_id, score, text FROM best").fetchall():
                    if valid_score(row[1]) is None or not valid_translation(row[2]):
                        lines.add(str(row[0]))
            return changed, sorted(lines)
        except sqlite3.Error as exc:
            log.warn(f"清理无效评分失败: {exc}")
            return 0, []

    def best_candidate(self, lid: str) -> dict | None:
        """这一行来自 tr 的最高有效分候选（无效译文不参选）。"""
        rows = self.db.execute(
            """SELECT engine, model_id, text, score FROM tr
                WHERE line_id=? AND typeof(score) IN ('integer', 'real')
                  AND score >= 0 AND score <= 100
                ORDER BY score DESC""", (lid,)).fetchall()
        for row in rows:
            if valid_translation(row["text"]):
                return dict(row)
        return None

    def best_row(self, lid: str) -> dict | None:
        row = self.db.execute(
            "SELECT engine, model_id, text, score FROM best WHERE line_id=?", (lid,)).fetchone()
        return dict(row) if row else None

    def write_best(self, lid: str, candidate: dict, now: float | None = None) -> int:
        """按 best 管线选出的候选写入；调用方负责事务。"""
        if not valid_translation(candidate.get("text")) or valid_score(candidate.get("score")) is None:
            return 0
        now = time.time() if now is None else now
        return self.db.execute(
            """INSERT INTO best(line_id, engine, model_id, text, score, created_at,
                                updated_at, rev) VALUES (?,?,?,?,?,?,?,NULL)
               ON CONFLICT(line_id) DO UPDATE SET
                 engine=excluded.engine, model_id=excluded.model_id,
                 text=excluded.text, score=excluded.score,
                 updated_at=excluded.updated_at, rev=NULL""",
            (lid, candidate["engine"], candidate["model_id"], candidate["text"],
             candidate["score"], now, now)).rowcount

    def delete_best(self, lid: str) -> int:
        """删除已确认无效的 best；调用方负责事务。"""
        return self.db.execute("DELETE FROM best WHERE line_id=?", (lid,)).rowcount

    # ── 云端同步：编号账本 / 整条 rev 应用 / push 回执写回 ─────────────────
    @staticmethod
    def stream_source(table: str, model_id: str | None = None) -> str:
        return f"tr:{model_id}" if table == "tr" else table

    def local_rev(self, source: str) -> str | None:
        """已正常拉取确认的最新位置；push 编号不参与。"""
        row = self.db.execute(
            "SELECT rev FROM rev WHERE source=? AND origin='pull' ORDER BY id DESC LIMIT 1",
            (source,)).fetchone()
        return str(row[0]) if row else None

    def has_rev(self, source: str, rev: str) -> bool:
        """本地账本里已有该编号（来源可能是 pull 或 push）。"""
        return self.db.execute(
            "SELECT 1 FROM rev WHERE source=? AND rev=? LIMIT 1",
            (source, rev)).fetchone() is not None

    def record_push_rev(self, source: str, rev: str) -> None:
        self.db.execute(
            "INSERT OR IGNORE INTO rev(rev, source, origin, created_at) VALUES (?,?, 'push', ?)",
            (rev, source, time.time()))

    def has_pushed_tr_since(self, since: float) -> bool:
        """本轮是否有过服务端实际接受的 tr 新写入（子进程里 tr_written 不共享）。"""
        return self.db.execute(
            """SELECT 1 FROM rev
                WHERE origin='push' AND source LIKE 'tr:%' AND created_at>=?
                LIMIT 1""", (since,)).fetchone() is not None

    def pending_lines(self, after: str = "", limit: int = 1000) -> list[dict]:
        rows = self.db.execute(
            """SELECT id, src_text, src_lang, tgt_lang, created_at
                 FROM line WHERE rev IS NULL AND id > ?
                ORDER BY id LIMIT ?""", (after, limit)).fetchall()
        return [dict(row) for row in rows]

    def pending_trs(self, model_id: str, after: str = "", limit: int = 1000) -> list[dict]:
        rows = self.db.execute(
            """SELECT line_id, engine, text, score, created_at, updated_at
                 FROM tr WHERE rev IS NULL AND model_id=? AND line_id > ?
                ORDER BY line_id LIMIT ?""", (model_id, after, limit)).fetchall()
        return [dict(row) for row in rows]

    def apply_pull(self, table: str, model_id: str | None, rev: str,
                   rows: list[dict], *, record: bool = True) -> int:
        """应用一整条 rev（调用方保证所有页都已收齐）；失败由 sqlite 事务整体回滚。

        tr 的本地待推行仅在“严格更好”时保留；同优先级而内容不同按服务端当前行胜。
        record=False 用于冲突定点补拉：不写 rev 账本，也不动 localRev。
        """
        source = self.stream_source(table, model_id)
        ids: list[str] = []
        with self.db:
            for row in rows:
                if table == "line" and (
                        not valid_translation(row.get("src_text"))
                        or not valid_language(row.get("src_lang"))
                        or not valid_language(row.get("tgt_lang"))):
                    continue
                if table in ("tr", "best") and not valid_translation(row.get("text")):
                    continue
                if table in ("tr", "best"):
                    existing_line = self.db.execute(
                        "SELECT src_text, src_lang, tgt_lang FROM line WHERE id=?",
                        (str(row["line_id"]),)).fetchone()
                    if existing_line is not None and (
                            not valid_translation(existing_line[0])
                            or not valid_language(existing_line[1])
                            or not valid_language(existing_line[2])):
                        continue
                if table == "line":
                    lid = str(row["id"])
                    ids.append(lid)
                    old = self.db.execute(
                        "SELECT src_text, src_lang, tgt_lang FROM line WHERE id=?",
                        (lid,)).fetchone()
                    incoming = (row["src_text"], row["src_lang"], row["tgt_lang"])
                    if old is not None and tuple(old) != incoming:
                        raise ValueError(f"line {lid} 的内容与 id 不一致，拒绝覆盖")
                    self.db.execute(
                        """INSERT INTO line(id, src_text, src_lang, tgt_lang, created_at, rev)
                           VALUES (?,?,?,?,?,?)
                           ON CONFLICT(id) DO UPDATE SET
                             created_at=excluded.created_at, rev=excluded.rev
                           WHERE line.src_text IS excluded.src_text
                             AND line.src_lang IS excluded.src_lang
                             AND line.tgt_lang IS excluded.tgt_lang""",
                        (lid, row["src_text"], row["src_lang"], row["tgt_lang"],
                         row["created_at"], rev))
                elif table == "tr":
                    if not model_id:
                        raise ValueError("tr pull 需要 model_id")
                    rid = str(row["line_id"])
                    ids.append(rid)
                    incoming_model = row.get("model_id", model_id)
                    if incoming_model != model_id:
                        raise ValueError("tr pull 的 model_id 与流不一致")
                    self.db.execute(
                        """INSERT INTO tr(line_id, model_id, engine, text, score,
                                           created_at, updated_at, rev)
                           VALUES (?,?,?,?,?,?,?,?)
                           ON CONFLICT(line_id, model_id) DO UPDATE SET
                             engine=excluded.engine, text=excluded.text,
                             score=excluded.score, created_at=excluded.created_at,
                             updated_at=excluded.updated_at, rev=excluded.rev
                           WHERE tr.rev IS NOT NULL OR NOT (
                             (tr.score IS NOT NULL AND excluded.score IS NULL)
                             OR (tr.score IS NOT NULL AND excluded.score IS NOT NULL
                                 AND tr.score > excluded.score)
                             OR (tr.score IS excluded.score
                                 AND tr.updated_at > excluded.updated_at))""",
                        (rid, model_id, row["engine"], row["text"], row.get("score"),
                         row["created_at"], row["updated_at"], rev))
                elif table == "best":
                    lid = str(row["line_id"])
                    ids.append(lid)
                    self.db.execute(
                        """INSERT INTO best(line_id, engine, model_id, text, score,
                                            created_at, updated_at, rev)
                           VALUES (?,?,?,?,?,?,?,?)
                           ON CONFLICT(line_id) DO UPDATE SET
                             engine=excluded.engine, model_id=excluded.model_id,
                             text=excluded.text, score=excluded.score,
                             created_at=excluded.created_at,
                             updated_at=excluded.updated_at, rev=excluded.rev""",
                        (lid, row["engine"], row["model_id"], row["text"], row.get("score"),
                         row["created_at"], row["updated_at"], rev))
                elif table == "model":
                    mid = str(row.get("id") or "").strip()
                    name = str(row.get("name") or "").strip()
                    if not mid or not name:
                        raise ValueError("model pull 需要非空 id 和 name")
                    existing = self.db.execute(
                        "SELECT id, name FROM model WHERE id=? OR name=?",
                        (mid, name)).fetchone()
                    if existing is not None and (existing["id"], existing["name"]) != (mid, name):
                        raise ValueError(f"model {name}/{mid} 与本地的 name↔id 映射不一致")
                    ids.append(mid)
                    self.db.execute(
                        """INSERT INTO model(id, name, label, role, updated_at, rev)
                           VALUES (?,?,?,?,?,?)
                           ON CONFLICT(id) DO UPDATE SET name=excluded.name,
                             label=excluded.label, role=excluded.role,
                             updated_at=excluded.updated_at, rev=excluded.rev""",
                        (mid, name, row["label"], row["role"],
                         row["updated_at"], rev))
                else:
                    raise ValueError(f"未知同步表: {table}")
            if record:
                self.db.execute(
                    """INSERT OR IGNORE INTO rev(rev, source, origin, created_at)
                       VALUES (?,?, 'pull', ?)""", (rev, source, time.time()))
        # 行真的被 pull 到时，先前的冲突目标就算拿到当前结果了（哪怕本地更优而保留）。
        pending = self.sync_conflicts.get(source)
        if pending and ids:
            for rid in ids:
                pending.pop(rid, None)
            if not pending:
                self.sync_conflicts.pop(source, None)
        return len(rows)

    def writeback_push(self, table: str, model_id: str | None, submitted: list[dict],
                       results: list[dict]) -> dict:
        """按 results 写回逐行编号；提交后本地又被改动时用字段守卫放弃写回。

        返回 {"written": 实际写回编号的行数, "conflicts": [(id, 服务端 rev)]}。
        `written` 状态表示服务端真的分配了新编号；仅这些才可能写 push 账本。
        """
        source = self.stream_source(table, model_id)
        by_id = {(row["id"] if table == "line" else row["line_id"]): row for row in submitted}
        conflicts: list[tuple[str, str]] = []
        count = 0
        rev_written: dict[str, int] = {}
        rev_ok: dict[str, int] = {}
        with self.db:
            for item in results:
                rid = str(item["id"])
                status = item["status"]
                submitted_row = by_id.get(rid)
                if submitted_row is None:
                    raise ValueError(f"push 回执多了未提交的行: {rid}")
                if status == "rejected":
                    continue
                rev = str(item["rev"])
                if status == "conflict":
                    conflicts.append((rid, rev))
                    rev_written.pop(rev, None)
                    continue
                if status == "written":
                    rev_ok[rev] = rev_ok.get(rev, 0) + 1
                elif status != "unchanged":
                    raise ValueError(f"未知 push 状态: {status!r}")
                changed = 0
                if table == "line":
                    cur = self.db.execute(
                        """UPDATE line SET rev=? WHERE id=? AND rev IS NULL
                           AND src_text IS ? AND src_lang IS ? AND tgt_lang IS ?
                           AND created_at IS ?""",
                        (rev, rid, submitted_row["src_text"], submitted_row["src_lang"],
                         submitted_row["tgt_lang"], submitted_row["created_at"]))
                    changed = cur.rowcount
                elif table == "tr":
                    cur = self.db.execute(
                        """UPDATE tr SET rev=? WHERE line_id=? AND model_id=?
                           AND rev IS NULL AND engine IS ? AND text IS ? AND score IS ?
                           AND created_at IS ? AND updated_at IS ?""",
                        (rev, rid, model_id, submitted_row["engine"], submitted_row["text"],
                         submitted_row.get("score"), submitted_row["created_at"],
                         submitted_row["updated_at"]))
                    changed = cur.rowcount
                else:
                    raise ValueError("只有 line/tr 可以 push")
                count += int(changed > 0)
                if status == "written" and changed:
                    rev_written[rev] = rev_written.get(rev, 0) + 1
                    if table == "tr":
                        self.tr_written = True
            # 只有同一新 rev 的所有 written 行都在本地成功写回，才记 push 账本；
            # 有一条没写回就留给下一次 pull 补齐，避免凭编号跳过缺失的行。
            for rev, written_n in rev_written.items():
                if written_n == rev_ok.get(rev, 0):
                    self.record_push_rev(source, rev)
        pending = self.sync_conflicts.get(source)
        if conflicts:
            pending = self.sync_conflicts.setdefault(source, {})
            for rid, rev in conflicts:
                pending[rid] = rev
        if pending:
            for item in results:
                if item["status"] != "conflict":
                    pending.pop(str(item["id"]), None)
            if not pending:
                self.sync_conflicts.pop(source, None)
        return {"written": count, "conflicts": conflicts}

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
