"""报告渲染：一个视频跑完后的统计（识别/清洗/翻译、各模型行数与分数）。"""

from __future__ import annotations

import statistics
from pathlib import Path

from ..modelhub.params import engine_label
from ..utils.log import get_logger
from ..utils.util import _percentile, _render_table, fmt_dur

log = get_logger("报告")


def print_report(src: Path, stats: dict | None, total_lines: int, out_cues: int,
                 clean_info: dict | None = None, phases: dict | None = None,
                 segments: list[dict] | None = None) -> None:
    """每个视频跑完的统计报告：各模型翻了多少行、均分、被采用多少、花了多久。"""
    log.info(f"报告 {src.name}")
    stats = stats or {}
    lines = max(1, total_lines)
    log.info(f"字幕行数 {total_lines}" + (f"  →  输出 {out_cues} 条" if out_cues else ""))
    if phases:
        parts = [f"{name} {fmt_dur(phases.get(key, 0))}"
                 for name, key in (("识别", "asr"), ("清洗", "clean"), ("翻译", "translate"))
                 if phases.get(key)]
        if phases.get("total") or parts:
            log.info(f"本集用时 {fmt_dur(phases.get('total', 0))}"
                     + (f"（{' / '.join(parts)}）" if parts else ""))
    if clean_info:
        parts = [f"{engine_label(k)} 删{v.get('dropped', 0)}行"
                 for k, v in clean_info.items() if isinstance(v, dict)]
        if parts:
            log.info("清洗融合 " + "，".join(parts))

    engines = stats.get("engines") or []
    if not engines and stats.get("wins"):
        # 旧缓存里只有汇总：按 wins/mean 补一张简化表
        wins = stats.get("wins") or {}
        mean = stats.get("mean") or {}
        engines = [{"label": engine_label(k), "model": "-", "lines": wins.get(k, 0),
                    "avg_score": mean.get(k), "wins": v, "seconds": 0.0}
                   for k, v in wins.items()]
    if not engines:
        log.info("（这一集没有走翻译，没有引擎明细）")
        return

    rows = []
    total_used = 0
    total_time = 0.0
    for item in engines:
        n = int(item.get("lines") or 0)
        wins = int(item.get("wins") or 0)
        secs = float(item.get("seconds") or 0.0)
        total_used += wins
        total_time += secs
        avg = item.get("avg_score")
        hi = item.get("max_score")
        lo = item.get("min_score")
        sd = item.get("stdev")
        p90 = item.get("p90")
        p95 = item.get("p95")
        rows.append([
            str(item.get("label") or item.get("engine") or "-"),
            str(item.get("model") or "-"),
            str(n),
            f"{n / lines * 100:.0f}%",
            "-" if avg is None else f"{avg:.2f}",
            "-" if sd is None else f"{sd:.2f}",
            "-" if p90 is None else f"{p90:.2f}",
            "-" if p95 is None else f"{p95:.2f}",
            "-" if lo is None else f"{lo:.2f}",
            "-" if hi is None else f"{hi:.2f}",
            str(wins),
            f"{wins / max(out_cues, 1) * 100:.0f}%",
            fmt_dur(secs),
        ])
    # 合计行的均分 = 最终写进字幕的那批译文的平均分
    final_scores = [float(seg["zh_score"]) for seg in (segments or [])
                    if seg.get("zh_score") is not None]
    if not final_scores and stats.get("final_mean") is not None:
        final_scores = [float(stats["final_mean"])]
    final_mean = f"{sum(final_scores) / len(final_scores):.2f}" if final_scores else "-"
    if final_mean == "-":
        # 旧缓存里没存每行分数：用各引擎「均分 × 采用条数」加权估一个
        num = den = 0.0
        for item in engines:
            avg, wins = item.get("avg_score"), int(item.get("wins") or 0)
            if avg is not None and wins:
                num += float(avg) * wins
                den += wins
        if den:
            final_mean = f"≈{num / den:.2f}"
    final_hi = f"{max(final_scores):.2f}" if final_scores else "-"
    final_lo = f"{min(final_scores):.2f}" if final_scores else "-"
    final_sd = f"{statistics.pstdev(final_scores):.2f}" if len(final_scores) > 1 else "-"
    final_p90 = f"{_percentile(final_scores, 90):.2f}" if final_scores else "-"
    final_p95 = f"{_percentile(final_scores, 95):.2f}" if final_scores else "-"
    rows.append(["合计", "", "", "", final_mean, final_sd, final_p90, final_p95,
                 final_lo, final_hi, str(total_used),
                 f"{total_used / max(out_cues, 1) * 100:.0f}%", fmt_dur(total_time)])
    for line_text in _render_table(
            ["引擎", "模型文件", "翻译", "占行数", "均分", "标准差", "P90", "P95",
             "最低", "最高", "采用", "占比", "用时"],
            rows,
            aligns=["<", "<", ">", ">", ">", ">", ">", ">", ">", ">", ">", ">", ">"],
            maxw=[14, 20, 5, 6, 7, 7, 7, 7, 7, 7, 5, 5, 6]):
        text = line_text.strip()
        if text:
            log.info(text)
    if stats.get("untranslated"):
        log.info(f"另有 {stats['untranslated']} 句没拿到合格译文，保留原文")
    if final_scores:
        log.info(f"合计 均分{final_mean} / σ{final_sd} / P90 {final_p90} / P95 {final_p95}"
                 f" / {final_lo}~{final_hi} = 最终字幕（择优后 {len(final_scores)} 条）")
    log.info("注：分数为 CometKiwi ×100（0~100）；占行数 = 给出合格译文的行数占比；"
             "采用 = 择优后写进字幕的条数；P90/P95 越接近均分说明尾部越稳")
