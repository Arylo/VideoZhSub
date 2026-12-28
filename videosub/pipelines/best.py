"""本地 best 的清理与重算管线。

候选须评分有效（有限且在 0..100 内），且至少含一个 Unicode 文字或数字。
文字包括汉字、日文假名及各语种字母，不限英文；纯数字也有效。有效 best 保留，
本地候选只有更高分才会替换它。数据库读写在 services/memory.py，时机和规则在这里。
"""

from __future__ import annotations

import sqlite3
import time

from ..services.memory import valid_score
from ..utils.text import valid_translation
from ..utils.log import get_logger

log = get_logger("记忆")


def recompute(mem, line_ids) -> int:
    """重算指定行的本地 best，返回变化的行数。

    有效的当前 best 是候选之一：本地只有部分模型时，不会用较低分的本地译文
    覆盖已经拉到的远端 best；平分也保留它。当前 best 无效时，有有效 tr 候选就换掉，
    没有任何有效候选则删除它。写过的 best 一律 rev=NULL，不是待推项；由后续拉取或重算更新。
    """
    if mem is None or mem.conn is None:
        return 0
    ids = sorted({str(lid) for lid in (line_ids or ())})
    if not ids:
        return 0
    changed = 0
    try:
        now = time.time()
        with mem.conn:
            for lid in ids:
                candidate = mem.best_candidate(lid)
                current = mem.best_row(lid)
                current_valid = (
                    current is not None
                    and valid_score(current.get("score")) is not None
                    and valid_translation(current.get("text"))
                )
                if candidate is None:
                    if current is not None and not current_valid:
                        changed += mem.delete_best(lid)
                    continue
                if current_valid and valid_score(current["score"]) >= candidate["score"]:
                    continue
                changed += mem.write_best(lid, candidate, now)
        return changed
    except sqlite3.Error as exc:
        log.warn(f"重算本地 best 失败，保持原样: {exc}")
        return 0


def repair_local(mem) -> int:
    """删除无效译文及耗时、重置无效分，然后统一重算受影响的 best。"""
    if mem is None or mem.conn is None:
        return 0
    removed = mem.purge_invalid_translations()
    reset, lines = mem.reset_invalid_scores()
    changed = recompute(mem, set(removed) | set(lines))
    if removed or reset or changed:
        log.info(f"清理无效译文涉及 {len(removed)} 行、无效评分 {reset} 条，重算 best {changed} 行")
    return changed
