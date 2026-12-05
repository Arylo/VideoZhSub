"""CrispASR 绑定（第三方）：GPU 后端选择 + 音频解码。

与音频数据本身有关的纯逻辑（切块、线程数、单块时长）在 ``utils/audio.py``；
模型行为（VAD / 识别 / 对齐）在 ``modelhub/adapters/*``。
"""

from __future__ import annotations

import numpy as np

from ..utils import env


def default_backend() -> str:
    """本平台的默认 GPU 后端：macOS 用 Metal，其它（Windows）用 Vulkan。"""
    return "metal" if env.IS_MACOS else "vulkan"

def gpu_backend(prefer: str | None = None) -> str:
    """请求 GPU 后端（不传 = 本平台默认）；setter 抛错时再请求 CPU。

    set_gpu_backend 不报告设备探测结果，实际设备以 session 的 native 日志为准。

    必须在 open session 之前调用。注意：
    - macOS/Apple Silicon 只有 Metal（ggml-metal），没有 Vulkan；
    - 部分 RDNA3 核显的 Vulkan coopmat 路径会让进程直接 0xC0000409 崩溃，
      所以只要候选里有 Vulkan 就默认关掉 coopmat（实测关掉后正常且更快）。
    """
    prefer = prefer or default_backend()
    # macOS 只有 Metal：配置里残留的 vulkan（从 Windows 迁过来的 .env）直接当 cpu，
    # 别先空试一次再回落。Windows 保持 prefer → vulkan → cpu 的老顺序。
    if env.IS_MACOS and prefer != "metal":
        prefer = "cpu"
    order = [prefer, "cpu"] if env.IS_MACOS else [prefer, "vulkan", "cpu"]
    if "vulkan" in order:
        env.set_default(env.GGML_VK_DISABLE_COOPMAT, "1")

    import crispasr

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
