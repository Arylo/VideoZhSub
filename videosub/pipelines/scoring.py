"""管线：打分相关的编排 —— 复译目标挑选 + 给历史条目补分。

真正的打分模型在 ``modelhub/adapters/cometkiwi-wmt22.py``；这里只管「挑哪几行复译」
和「--fix-scores 怎么补」。
"""

from __future__ import annotations

from videosub.modelhub import adapters
from videosub.modelhub.params import engine_cfg, engine_label
from videosub.utils.util import _percentile, log, prepare_hf_env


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


def fix_scores(cfg: dict) -> int:
    """把记忆库里 score 为空的条目补上（旧版的单候选行跳过了打分）。"""
    from videosub.services import memory as tmmem

    mem = tmmem.open_memory(cfg)
    if mem is None:
        log("翻译记忆库未启用。")
        return 1
    prepare_hf_env(cfg)
    items = mem.missing_scores()
    if not items:
        log("没有缺分的译文，库是干净的。")
        return 0
    log(f"缺分 {len(items)} 条，开始用 CometKiwi 补分…")
    comet = adapters.get("cometkiwi")
    batch = max(1, int(engine_cfg(cfg, "cometkiwi", ("batch_size",)).get("batch_size", 8)))
    raw = comet.score([(it["src_text"], it["text"]) for it in items], cfg, batch)
    flat = None if raw is None else [round(float(v) * 100.0, 4) for v in raw]
    if flat is None:
        log("[错误] 打分失败（CometKiwi 加载不了或预测出错）。")
        return 2
    written = mem.set_scores([(it["line_id"], it["engine"], score)
                              for it, score in zip(items, flat)])
    lines = mem.refresh_best({it["line_id"] for it in items})
    log(f"补分完成：{written} 条，重算 best {lines} 行。")
    stats = mem.stats()
    for engine, info in stats.get("engines", {}).items():
        log(f"  {engine_label(engine):16} {info['count']:6} 条   均分 {info['avg_score']}")
    log(f"  剩余无分条数: {stats.get('unscored', 0)}")
    mem.close()
    return 0
