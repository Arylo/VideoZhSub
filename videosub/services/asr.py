"""CrispASR 绑定（第三方）：GPU 后端选择 + 音频解码。

与音频数据本身有关的纯逻辑（切块、线程数、单块时长）在 ``utils/audio.py``；
模型行为（VAD / 识别 / 对齐）在 ``modelhub/adapters/*``。
"""

from __future__ import annotations

import numpy as np

from ..utils import env


def gpu_backend(prefer: str = "vulkan") -> str:
    """优先 Vulkan。失败就退回编译时的默认（CPU）。必须在 open session 之前调用。

    注意：RDNA3 核显（780M/gfx1103）的 coopmat 路径会让进程直接 0xC0000409 崩溃，
    所以选 Vulkan 时默认关掉 coopmat（实测关掉后正常且更快）。
    """
    if prefer == "vulkan" or env.get(env.GGML_VK_DISABLE_COOPMAT):
        env.set_default(env.GGML_VK_DISABLE_COOPMAT, "1")

    import crispasr

    order = [prefer, "vulkan", "cpu"] if prefer else ["vulkan", "cpu"]
    seen = set()
    for name in order:
        if not name or name in seen:
            continue
        seen.add(name)
        try:
            crispasr.set_gpu_backend(name)
            return name
        except Exception:
            continue
    return "cpu"


def load_pcm(path) -> np.ndarray:
    """用 crispasr 自带的解码器读成 16k 单声道 float32。"""
    import crispasr

    from ..utils.audio import SR

    audio = crispasr.load_audio(str(path), sample_rate=SR)
    data = np.asarray(audio.samples, dtype=np.float32)
    if data.ndim > 1:
        data = data.mean(axis=1).astype(np.float32)
    return np.ascontiguousarray(data, dtype=np.float32)
