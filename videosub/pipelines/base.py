"""管线基类：两条管线只有「什么时候打分入库」不同。"""

from __future__ import annotations


class Pipeline:
    """翻译管线的策略接口。"""

    key = "base"
    resident = False
    describe = ""

    def translate(self, *, name: str, label: str, llm, src_list: list[str],
                  need: list[int], src_code: str, tgt_code: str, got: list,
                  misses: dict, fresh: dict, secs: dict, commit) -> None:
        """把这个引擎要翻的行翻出来。

        commit(engine, idxs) 会「立刻打分 + 写库」（常驻管线按批调，非驻留最后调一次）。
        """
        raise NotImplementedError

    def __repr__(self) -> str:
        return f"<Pipeline {self.key}>"
