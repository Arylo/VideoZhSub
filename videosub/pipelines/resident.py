"""管线 1：CometKiwi 常驻 —— 翻一批 → 评分 → 入库这一批 → 下一批。

中途崩溃/被杀时，已完成并评分的批次不会重跑（记忆库里带着分数）。
"""

from __future__ import annotations

from videosub.utils.util import log

from .base import Pipeline


class ResidentPipeline(Pipeline):
    key = "resident"
    resident = True
    describe = "CometKiwi 常驻：翻一批 → 评分 → 入库（逐批）"

    def translate(self, *, name, label, llm, src_list, need, src_code, tgt_code,
                  got, misses, fresh, secs, commit) -> None:
        done = 0
        for chunk in llm.translate_iter(src_list, src_code, tgt_code):
            idxs: list[int] = []
            for rel, text, sec in chunk:
                i = need[rel]
                if sec is not None:
                    secs[name][i] = sec
                if not text:
                    misses[name].add(i)
                else:
                    got[i] = text
                    fresh[name].add(i)
                    idxs.append(i)
            commit(name, idxs)          # 这一批立刻评分 + 入库
            done += len(chunk)
            log(f"    [{label}] 已入库 {done}/{len(need)} 句")
