"""管线 3：VAD → ASR → ForcedAligner（语音 → 带时间轴的分段）。

三步都在这里串起来（实现分别在对应模型的适配器里）：
    1. services.asr.load_pcm             读 16k 单声道
    2. adapters.get("asr").transcribe    Silero VAD 掐静音 → 切块 → Qwen3-ASR 识别
    3. adapters.get("aligner").align     Qwen3 ForcedAligner 重算时间轴（字幕分段靠它）

没有这一步就没有时间轴；对齐失败/关闭时退回 ASR 的块级时间。
"""

from __future__ import annotations

import time
from pathlib import Path

from videosub.modelhub import adapters
from videosub.services import asr as asr_crisp
from videosub.utils.text import guess_language
from videosub.utils.log import get_logger
from videosub.utils.util import fmt_ts

log = get_logger("识别")


def run(model_path: str, wav: Path, cfg: dict, total: float) -> dict:
    """VAD → Qwen3-ASR（CrispASR）识别 → Qwen3 ForcedAligner 校对。"""
    acfg = cfg.get("asr", {}) or {}
    t0 = time.time()
    pcm = asr_crisp.load_pcm(wav)
    if len(pcm) == 0:
        return {"language": "", "segments": [], "duration": total, "info": {}}

    log.info(f"音频 {len(pcm) / 16000:.1f}s，切块上限 {acfg.get('chunk_seconds', 60)}s"
             + ("，VAD=Silero" if acfg.get("vad", True) else ""))
    last = [-100.0]

    def on_progress(done: float, overall: float) -> None:
        pct = done / max(overall, 0.1) * 100.0
        if pct - last[0] >= 10.0:
            last[0] = pct
            log.info(f"识别 {pct:5.1f}%  ({fmt_ts(done)} / {fmt_ts(overall)})")

    segments, asr_info = adapters.get("asr").transcribe(pcm, cfg, on_progress=on_progress)
    speech = asr_info.get("seconds") or 0.0
    audio = asr_info.get("audio_seconds") or speech or 1.0
    log.info(f"识别完成: {len(segments)} 段（对齐前）, 后端={asr_info['backend']}, "
             f"{asr_info['chunks']} 块, 语音 {speech:.0f}s/{audio:.0f}s ({speech / audio * 100:.0f}%), "
             f"用 {asr_info['elapsed']:.0f}s ({speech / max(asr_info['elapsed'], 0.1):.1f}× 实时)")
    if not segments:
        return {"language": "", "segments": [], "duration": total, "info": asr_info}

    align_report = None
    if acfg.get("align", True) and cfg.get("asr_aligner"):
        log.info("Qwen3 ForcedAligner 重算时间轴…")
        ta = time.time()
        before = len(segments)      # 对齐前段数；align 会替换 segments，不能事后再取
        segments, align_report = adapters.get("aligner").align(segments, pcm, cfg)
        cov = align_report.get("coverage") or 0.0
        if align_report.get("skipped"):
            log.warn(f"对齐跳过：{align_report['skipped']}")
        else:
            delta = align_report.get("delta_mean")
            log.info(f"对齐重建 {align_report.get('rebuilt', 0)} 段 (原 {before} 段), "
                     f"词对齐覆盖率 {cov * 100:.0f}%"
                     + (f", 平均修正 {delta * 1000:.0f}ms" if delta is not None else "")
                     + f", 用 {time.time() - ta:.0f}s")
    else:
        log.info("未启用对齐（没有 ForcedAligner 或 asr.align=false）")

    language = (acfg.get("language") or "").strip().lower()
    if not language or language == "auto":
        language = guess_language(" ".join(s["text"] for s in segments))
    log.info(f"语种判定: {language or '未知'}")
    return {"language": language, "segments": segments, "duration": total,
            "info": asr_info, "align": align_report}
