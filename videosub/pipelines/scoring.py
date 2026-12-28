"""管线：打分相关的编排 —— 复译目标挑选 + 给历史条目补分。

真正的打分模型在 ``modelhub/adapters/cometkiwi-wmt22.py``；这里只管「挑哪几行复译」
和「--fix-scores 怎么补」。
"""

from __future__ import annotations

import math
import numbers

from . import best as best_pipeline
from videosub.modelhub import adapters
from videosub.modelhub.params import engine_cfg, engine_label
from videosub.utils.log import get_logger
from videosub.utils.util import _percentile, prepare_hf_env

log = get_logger("打分")


def _percentage(value) -> float | None:
    """把模型返回的 0..1 分数换成 0..100 的有限分；其它值不写库。"""
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        return None
    try:
        score = round(float(value) * 100.0, 4)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(score) or not 0.0 <= score <= 100.0:
        return None
    return score


def polish_targets(best_scores: list[float | None], pct: float) -> dict:
    """选出「复译」的目标行：最低 P<x> 的行 ∪ 还没有任何译文的行。

    best_scores[i] = 该行当前最高分；None 表示这行还没有合格译文。
    返回 {"targets": [...], "threshold": float|None, "worst": n, "empty": n}
    """
    scored = [(i, v) for i, v in enumerate(best_scores) if v is not None]
    empty = [i for i, v in enumerate(best_scores) if v is None]
    thr = None
    worst: list[int] = []
    if scored:
        thr = _percentile([v for _, v in scored], pct)
        want = max(1, int(round(len(scored) * pct / 100.0)))
        worst = [i for i, _ in sorted(scored, key=lambda x: x[1]) if _ <= thr][:want]
    return {"targets": sorted(set(worst) | set(empty)),
            "threshold": thr, "worst": len(worst), "empty": len(empty)}


def rescore_rejected(mem, items: list[dict], cfg: dict) -> list[str]:
    """拒收译文按有效快照补分，返回实际写入的行号；调用方累计后统一重算 best。"""
    sync_log = get_logger("同步")
    try:
        pending = mem.missing_scores_for(items)
        if not pending:
            return []
        prepare_hf_env(cfg)
        sync_log.info(f"待补分拒收 {len(pending)} 条，开始用 CometKiwi 补分…")
        comet = adapters.get("cometkiwi")
        batch = max(1, int(engine_cfg(cfg, "cometkiwi", ("batch_size",)).get("batch_size", 8)))
        raw = comet.score([(it["src_text"], it["text"]) for it in pending], cfg, batch)
        if not isinstance(raw, (list, tuple)) or len(raw) != len(pending):
            sync_log.warn("补分失败或结果数量不符，本轮保留待补分译文。")
            return []
        scored = []
        for item, value in zip(pending, raw):
            score = _percentage(value)
            if score is not None:
                scored.append((item, score))
        if len(scored) != len(pending):
            sync_log.warn(f"{len(pending) - len(scored)} 条分数无效，保留待补分。")
        written = mem.set_rejected_scores(scored)
        sync_log.info(f"补分完成：{len(written)} 条；留待下次同步推送。")
        return sorted(set(written))
    except Exception as exc:  # noqa: BLE001
        sync_log.warn(f"补分失败，本轮跳过补分: {exc}")
        return []


def fix_scores(cfg: dict) -> int:
    """先清理库里的无效分并重算 best，再给待补分的条目逐条打分。"""
    from videosub.services import memory as tmmem

    mem = tmmem.open_memory(cfg)
    if mem is None:
        log.error("翻译记忆库未启用。")
        return 1
    try:
        best_pipeline.repair_local(mem)
        prepare_hf_env(cfg)
        items = mem.missing_scores()
        if not items:
            log.info("没有缺分的译文，库是干净的。")
            return 0
        log.info(f"缺分 {len(items)} 条，开始用 CometKiwi 补分…")
        comet = adapters.get("cometkiwi")
        batch = max(1, int(engine_cfg(cfg, "cometkiwi", ("batch_size",)).get("batch_size", 8)))
        raw = comet.score([(it["src_text"], it["text"]) for it in items], cfg, batch)
        if not isinstance(raw, (list, tuple)) or len(raw) != len(items):
            log.error("打分失败（CometKiwi 加载不了或预测出错）。")
            return 2
        scored = []
        for item, value in zip(items, raw):
            score = _percentage(value)
            if score is not None:
                scored.append((item, score))
        if len(scored) != len(items):
            log.warn(f"{len(items) - len(scored)} 条分数无效，保留缺分。")
        if not scored:
            log.error("打分失败（没有有效的分数）。")
            return 2
        written = mem.set_scores([(it["line_id"], it["model_id"], score)
                                   for it, score in scored])
        lines = best_pipeline.recompute(mem, {it["line_id"] for it, _ in scored})
        log.info(f"补分完成：{written} 条，重算 best {lines} 行。")
        stats = mem.stats()
        for engine, info in stats.get("engines", {}).items():
            log.info(f"{engine_label(engine):16} {info['count']:6} 条   均分 {info['avg_score']}")
        log.info(f"剩余无分条数: {stats.get('unscored', 0)}")
        return 0
    finally:
        mem.close()
