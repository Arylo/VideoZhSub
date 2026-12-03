"""管线 2：不常驻 —— 全部引擎翻完，再统一评分、统一入库。

适合内存吃紧（同时开了别的活）或 CometKiwi 加载失败的场合。
"""

from __future__ import annotations

from videosub.modelhub import adapters

from .base import Pipeline


class BatchPipeline(Pipeline):
    key = "batch"
    resident = False
    describe = "CometKiwi 不常驻：全部翻完再统一评分入库"

    def translate(self, *, name, label, llm, src_list, need, src_code, tgt_code,
                  got, misses, fresh, secs, commit) -> None:
        got_new = adapters.call(name, llm, src_list, src_code, tgt_code)
        line_secs = getattr(llm, "last_sec_per_line", []) or []
        for k, i in enumerate(need):
            if k < len(line_secs):
                secs[name][i] = line_secs[k]
            text = got_new[k] if k < len(got_new) else None
            if text is None:
                misses[name].add(i)
            else:
                got[i] = text
                fresh[name].add(i)
        commit(name, sorted(fresh[name]))     # 全部翻完统一评分入库
