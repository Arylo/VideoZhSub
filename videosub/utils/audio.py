"""PCM 切块与识别/对齐的公共参数（纯逻辑，不碰第三方绑定）。

真实解码/推理在 `services/asr.py`（crispasr）和 `modelhub/adapters/*`（各模型）。
``SR`` / ``DEFAULT_CHUNK`` / ``make_chunks`` 这几个只跟音频数据有关，所以放 utils。
"""

from __future__ import annotations

import numpy as np

SR = 16000
# 单块音频上限：qwen3 长音频一次过容易掉内容，aligner 也有 120s 限制
DEFAULT_CHUNK = 60.0


def os_cpu_list():
    """可用 CPU（Linux 上尊重 taskset 的亲和性）。"""
    import os

    try:
        return os.sched_getaffinity(0)  # Linux
    except AttributeError:
        return range(os.cpu_count() or 4)


def n_threads(cfg: dict, default: int = 8) -> int:
    """识别/对齐用几个线程：`asr.n_threads`，0 或没写就按 CPU 核数。"""
    acfg = cfg.get("asr", {}) or {}
    return int(acfg.get("n_threads") or 0) or (len(os_cpu_list()) or default)


def chunk_seconds(cfg: dict) -> float:
    """单块上限：`asr.chunk_seconds`，默认 60s。"""
    acfg = cfg.get("asr", {}) or {}
    return float(acfg.get("chunk_seconds") or DEFAULT_CHUNK)


def _split_point(pcm: np.ndarray, target: int, window: int = SR * 3,
                 floor: int = 0) -> int:
    """在 target 附近找能量最低的 20ms 点，避免从半个词切下去。

    ``floor`` 是允许的最小切点：必须大于上一块的起点，否则 `make_chunks` 会原地打转。
    """
    lo = max(SR, target - window, floor)
    hi = min(len(pcm) - SR, target + window)
    if hi <= lo:
        return target
    step = int(SR * 0.02)
    idx = np.arange(lo, hi, step)
    if len(idx) == 0:
        return target
    energy = np.array([np.abs(pcm[i:i + step]).mean() for i in idx])
    return int(idx[int(np.argmin(energy))])


def make_chunks(pcm: np.ndarray, max_seconds: float = DEFAULT_CHUNK) -> list[tuple[float, np.ndarray]]:
    """按静音点切块，返回 [(起始秒, pcm 片段)]。"""
    limit = int(max_seconds * SR)
    if len(pcm) <= limit:
        return [(0.0, pcm)]
    chunks: list[tuple[float, np.ndarray]] = []
    pos = 0
    while pos < len(pcm):
        end = min(len(pcm), pos + limit)
        if end < len(pcm):
            # 至少前进半块：chunk_seconds 很小时（< 3s 的搜索窗口），能量最低点可能
            # 落在当前切点之前，pos 倒退 = 死循环。
            end = _split_point(pcm, end, floor=pos + max(1, limit // 2))
        chunks.append((pos / SR, pcm[pos:end]))
        pos = end
    return chunks
