"""Silero VAD（vad）—— vad

阈值/静音长度这些参数的默认值在**同名的 .json 的 `options`** 里；程序里给的 cfg["asr"] 同名键优先；
这里只放行为：读参数、跑 VAD、把语音段拼成识别用的块。
"""

from __future__ import annotations

import contextlib
import os

from ...utils import env
from ...utils.audio import DEFAULT_CHUNK, SR, make_chunks
from .roles import VadAdapter


@contextlib.contextmanager
def _mute_native_logs():
    """whisper_vad_segments_from_probs 会往 stderr 刷每段日志，临时封掉。"""
    saved = os.dup(2)
    devnull = os.open(os.devnull, os.O_WRONLY)
    try:
        os.dup2(devnull, 2)
        yield
    finally:
        os.dup2(saved, 2)
        os.close(saved)
        os.close(devnull)


def _pick(acfg: dict, opts: dict, key: str, default):
    """config 的 asr.vad_*（显式覆盖）→ adapter json 的 options → 代码默认。"""
    if key in acfg:
        return acfg[key]
    return opts.get(key, default)


class Adapter(VadAdapter):
    """Silero VAD"""

    def settings(self, cfg: dict) -> dict:
        """这个 VAD 怎么跑（阈值、最小语音/静音、padding、合并间隔）。"""
        acfg = cfg.get("asr", {}) or {}
        opts = self.meta.get("options") or {}
        spec = acfg.get("vad_model") or ""
        return {
            "enabled": bool(acfg.get("vad", True)),
            "model": env.expand(spec) if spec else "",
            "threshold": float(_pick(acfg, opts, "threshold", 0.4)),
            "min_speech_ms": int(acfg.get("vad_min_speech_ms", 250)),
            "min_silence_ms": int(_pick(acfg, opts, "min_silence_ms", 300)),
            "pad_ms": int(_pick(acfg, opts, "pad_ms", 150)),
            "merge_gap_ms": int(_pick(acfg, opts, "merge_gap_ms", 800)),
            "min_ratio": float(acfg.get("vad_min_ratio", 0.05)),
            "max_seconds": float(acfg.get("chunk_seconds") or DEFAULT_CHUNK),
        }

    def slices(self, pcm, cfg: dict, n_threads: int = 8):
        """跑 Silero VAD，返回 [(起, 止)]（秒）；没开/模型缺失/结果异常时返回 None。"""
        v = self.settings(cfg)
        if not (v["enabled"] and v["model"] and os.path.isfile(v["model"]) and len(pcm)):
            return None
        import crispasr

        try:
            with _mute_native_logs():
                spans = crispasr.vad_slices(
                    pcm, v["model"], sample_rate=SR, threshold=v["threshold"],
                    min_speech_ms=v["min_speech_ms"], min_silence_ms=v["min_silence_ms"],
                    speech_pad_ms=v["pad_ms"], max_chunk_duration_s=v["max_seconds"],
                    n_threads=n_threads)
        except Exception:  # noqa: BLE001
            return None
        out = [(float(s.start), float(s.end)) for s in spans if s.end > s.start]
        if not out:
            return None
        total = sum(e - b for b, e in out)
        # VAD 判成「几乎没语音」时宁可退回旧切法，别把整片吃掉
        if total / max(len(pcm) / SR, 1e-6) < v["min_ratio"]:
            return None
        return out

    def speech_chunks(self, pcm, cfg: dict):
        """按 VAD 语音段切块；返回 ([(起始秒, pcm 片段)], 语音占比)。

        VAD 不可用时退回「60s + 能量最低点」切法，占比记 1.0。
        """
        spans = self.slices(pcm, cfg)
        if not spans:
            return make_chunks(pcm, float((cfg.get("asr", {}) or {}).get("chunk_seconds")
                                         or DEFAULT_CHUNK)), 1.0
        v = self.settings(cfg)
        # 短停顿（< merge_gap）不值得切：合并，减少「chunk 边界吞字」
        gap = v["merge_gap_ms"] / 1000.0
        limit = v["max_seconds"]
        merged: list[list[float]] = []
        for begin, end in spans:
            if merged and begin - merged[-1][1] <= gap and (end - merged[-1][0]) <= limit:
                merged[-1][1] = end
            else:
                merged.append([begin, end])

        chunks: list[tuple[float, "object"]] = []
        for begin, end in merged:
            a = max(0, int(begin * SR))
            b = min(len(pcm), int(end * SR))
            if b - a < int(0.2 * SR):          # 太短的碎片丢掉
                continue
            chunks.append((a / SR, pcm[a:b]))
        total = sum((len(block) / SR) for _, block in chunks)
        return chunks, total / max(len(pcm) / SR, 1e-6)
