"""管线：同步 push 回执拒收后的本地结算。

收拢一次运行内的拒收事件，在拉取 best 之后按快照复核、清理、补分，最后统一
重算一次本地 best。被清理的译文成为记忆库缺失项，由翻译管线按需重译。
"""

from __future__ import annotations

from . import best as best_pipeline

LINE_REASONS = frozenset(("invalid_source", "invalid_language"))
TR_REASONS = frozenset(("invalid_score", "invalid_translation"))


class RejectRun:
    """一次主流程内的拒收运行态；推送回执写入，收尾时结算。"""

    def __init__(self, mem, cfg: dict | None = None):
        self.mem = mem
        self.cfg = cfg or {}
        self.rejected_lines: dict[str, dict] = {}
        self.rejected_trs: dict[tuple[str, str], dict] = {}
        self.rescored: set[str] = set()

    def record_line(self, row: dict, reason: str) -> None:
        if reason not in LINE_REASONS:
            raise ValueError(f"未知 line 拒收原因: {reason!r}")
        self.rejected_lines[str(row["id"])] = dict(row)

    def record_tr(self, model_id: str, row: dict, reason: str) -> None:
        if reason not in TR_REASONS:
            raise ValueError(f"未知 tr 拒收原因: {reason!r}")
        self.rejected_trs[(str(model_id), str(row["line_id"]))] = {
            **row, "model_id": str(model_id), "reason": reason}

    def has_work(self) -> bool:
        return bool(self.rejected_lines or self.rejected_trs or self.rescored)

    def settle(self) -> dict:
        """按快照结算已记录的拒收；返回本次实际处理的行号与受影响行。"""
        line_items = list(self.rejected_lines.values())
        tr_items = list(self.rejected_trs.values())
        self.rejected_lines.clear()
        self.rejected_trs.clear()

        affected = set(self.rescored)
        cleared = set(self.mem.purge_rejected_lines(line_items))
        if cleared:
            affected.difference_update(cleared)
            self.rescored.difference_update(cleared)
            tr_items = [item for item in tr_items if str(item["line_id"]) not in cleared]

        removed: list[str] = []
        written: list[str] = []
        if tr_items:
            from . import scoring

            affected.update(str(item["line_id"]) for item in tr_items)
            removed = self.mem.purge_invalid_translations(
                [item for item in tr_items if item["reason"] == "invalid_translation"])
            written = scoring.rescore_rejected(
                self.mem,
                [item for item in tr_items if item["reason"] == "invalid_score"],
                self.cfg)
            self.rescored.update(written)

        affected.update(self.rescored)
        best_pipeline.recompute(self.mem, affected)
        return {
            "cleared_lines": sorted(cleared),
            "removed_translations": removed,
            "rescored_lines": sorted(written),
            "affected_lines": sorted(affected),
        }
