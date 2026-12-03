"""Qwen3-ASR 1.7B (JA-anime)（asr）—— asr

静态信息（仓库 / 文件名 / 匹配规则 / 状态）在 同名的 ``.json``；
这里放行为：切块（VAD 优先）→ CrispASR 会话识别 → 进度回调 + info 汇总。
"""

from __future__ import annotations

import time

from ...utils.audio import SR, chunk_seconds, make_chunks, n_threads
from .roles import ASRAdapter


class Adapter(ASRAdapter):
    """Qwen3-ASR 1.7B (JA-anime)"""

    def backend(self, cfg: dict) -> str:
        """CrispASR 的后端名（默认 qwen3）。"""
        return (cfg.get("asr", {}) or {}).get("backend") or "qwen3"

    def transcribe(self, pcm, cfg: dict, on_progress=None):
        """pcm(16k float32) → (segments, info)。"""
        import crispasr

        path = self.resolve()
        if path is None:
            raise SystemExit(f"[错误] 找不到 {self.label}（{self.meta['files'][0]}）")

        acfg = cfg.get("asr", {}) or {}
        backend = self.backend(cfg)
        threads = n_threads(cfg)
        language = acfg.get("language") or None
        use_gpu = bool(acfg.get("use_gpu", True))
        chunks = make_chunks(pcm, chunk_seconds(cfg))
        total_seconds = len(pcm) / SR
        t0 = time.time()
        segments: list[dict] = []

        if acfg.get("vad", True):
            from ...modelhub import adapters as registry_

            chunks = registry_.get("vad").speech_chunks(pcm, cfg)[0]

        with crispasr.Session(str(path), n_threads=threads, backend=backend,
                              use_gpu=use_gpu, n_gpu_layers=-1 if use_gpu else 0) as session:
            real_backend = getattr(session, "backend", backend)
            for offset, block in chunks:
                got = session.transcribe(block, SR, language=language)
                for seg in got:
                    text = (getattr(seg, "text", "") or "").strip()
                    if not text:
                        continue
                    segments.append({
                        "start": offset + float(seg.start),
                        "end": offset + float(seg.end),
                        "text": text,
                        "words": [
                            {"text": w.text,
                             "start": (offset + w.start) if w.start is not None else None,
                             "end": (offset + w.end) if w.end is not None else None}
                            for w in (getattr(seg, "words", None) or [])
                        ],
                    })
                if on_progress:
                    done = min(total_seconds, offset + len(block) / SR)
                    on_progress(done, total_seconds)

        info = {
            "backend": real_backend,
            "elapsed": time.time() - t0,
            "chunks": len(chunks),
            "seconds": sum(len(b) / SR for _, b in chunks),
            "audio_seconds": total_seconds,
            "language": language or "auto",
        }
        return segments, info
