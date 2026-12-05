"""Qwen3 ForcedAligner (ultra)（align）—— aligner

静态信息（仓库 / 文件名 / 匹配规则 / 状态）在 同名的 ``.json``；
这里放行为：拿 aligner 的词级时间 → 对回原文 → 按标点/停顿/字数重建字幕段。

qwen3 ASR 每块只返回一大段文本、没有可靠内部时间，所以校对不只是微调：
对齐结果直接决定每一句字幕的起止。
"""

from __future__ import annotations

from typing import Iterable

from ...utils.audio import SR, chunk_seconds, make_chunks, n_threads
from .roles import AlignAdapter

_SENT_END = "。！？!?…."
_PUNCT_ONLY = "，。！？!?…、；;：:．."


def _match_spans(transcript: str, words: Iterable) -> list[tuple[int, int, float, float, str]]:
    """把 aligner 的词按顺序对回原始 transcript（带标点）的字符区间。

    在原始串上查找，标点自然被跳过，所以切出来的文本仍带标点。
    """
    out: list[tuple[int, int, float, float, str]] = []
    cursor = 0
    for word in words:
        token = (getattr(word, "text", "") or "")
        if not token.strip():
            continue
        hit = transcript.find(token, cursor)
        if hit < 0:
            token = token.strip()
            hit = transcript.find(token, cursor) if token else -1
        if hit < 0 or not token:
            continue
        out.append((hit, hit + len(token), float(word.start), float(word.end), token))
        cursor = hit + len(token)
    return out


def _build_segments(transcript: str, spans: list[tuple[int, int, float, float, str]],
                    max_chars: int,
                    max_gap: float = 0.8) -> list[dict]:
    """用对齐后的词重建字幕段：句末标点 / 长间隔 / 字数上限 就断开。

    标点常常是单独一个 token，遇到它不新起一段，而是归到上一段末尾。
    """
    if not spans:
        return []
    segments: list[dict] = []
    start: float | None = None
    end: float | None = None
    c_start = c_end = None
    last_token = ""

    def flush() -> None:
        nonlocal start, end, c_start, c_end, last_token
        if start is None or end is None or c_start is None or c_end is None:
            return
        text = transcript[c_start:c_end].strip()
        if text:
            segments.append({"start": round(start, 3), "end": round(end, 3),
                             "text": text})
        start = end = None
        c_start = c_end = None
        last_token = ""

    for c0, c1, w_start, w_end, token in spans:
        punct = all(ch in _PUNCT_ONLY for ch in token)
        if start is None or c_start is None or c_end is None:
            start, end, c_start, c_end, last_token = w_start, w_end, c0, c1, token
            continue
        if punct:
            end, c_end, last_token = w_end, c1, token
            continue
        long_pause = end is not None and (w_start - end) > max_gap \
            and (c_end - c_start) >= 4
        too_long = (c1 - c_start) > max_chars
        after_sentence = last_token[-1:] in _SENT_END
        if long_pause or too_long or after_sentence:
            flush()
            start, end, c_start, c_end, last_token = w_start, w_end, c0, c1, token
        else:
            end, c_end, last_token = w_end, c1, token
    flush()
    return segments


class Adapter(AlignAdapter):
    """Qwen3 ForcedAligner (ultra)"""

    def align(self, segments: list[dict], pcm, cfg: dict) -> tuple[list[dict], dict]:
        """用强制对齐重算时间轴，并从词边界重建分段。"""
        import crispasr

        path = self.resolve()
        if path is None:
            raise SystemExit(f"[错误] 找不到 {self.label}（{self.meta['files'][0]}）")

        threads = n_threads(cfg)
        max_seconds = chunk_seconds(cfg)
        scfg = cfg.get("subtitle", {}) or {}
        max_chars = int(scfg.get("max_chars_per_line", 18)) * int(scfg.get("max_lines", 2))

        report = {"words": 0, "matched": 0, "coverage": 0.0, "delta_mean": None,
                  "rebuilt": 0, "chunks": 0, "failed": 0, "skipped": ""}
        if not segments:
            report["skipped"] = "无识别结果"
            return segments, report

        chunks = make_chunks(pcm, max_seconds)   # 对齐用等长切块（VAD 只给识别用）
        rebuilt: list[dict] = []
        deltas: list[float] = []

        for offset, block in chunks:
            lo, hi = offset, offset + len(block) / SR
            local = [s for s in segments if lo - 0.01 <= s["start"] < hi]
            if not local:
                continue
            transcript = " ".join(s["text"] for s in local)
            report["chunks"] += 1
            try:
                words = crispasr.align_words(str(path), transcript, block,
                                             t_offset=offset, n_threads=threads)
            except Exception as exc:  # noqa: BLE001
                report["skipped"] = f"对齐失败: {exc}"
                words = []
            report["words"] += len(words)
            if not words:
                report["failed"] += 1
                rebuilt.extend(local)
                continue

            spans = _match_spans(transcript, words)
            report["matched"] += len(spans)
            if not spans:
                report["failed"] += 1
                rebuilt.extend(local)
                continue

            # 校对前后差异（用整块起点做参照）
            old_start = min(s["start"] for s in local)
            new_start = min(sp[2] for sp in spans)
            deltas.append(abs(new_start - old_start))

            cues = _build_segments(transcript, spans, max_chars)
            if not cues:
                report["failed"] += 1
                rebuilt.extend(local)
                continue
            rebuilt.extend(cues)
            report["rebuilt"] += len(cues)

        if report["words"]:
            report["coverage"] = report["matched"] / report["words"]
        if deltas:
            report["delta_mean"] = sum(deltas) / len(deltas)
        if not rebuilt or report["failed"] == report["chunks"]:
            report["skipped"] = "对齐无有效结果，保留原始时间轴"
            return segments, report

        rebuilt.sort(key=lambda s: s["start"])
        for prev, cur in zip(rebuilt, rebuilt[1:]):
            if cur["start"] < prev["end"]:
                prev["end"] = max(prev["start"] + 0.12, cur["start"] - 0.01)
        return rebuilt, report
