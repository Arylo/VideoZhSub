"""GGUF 文件头解析（只读，纯函数）：拿架构名和文件大小，给日志说清「这是哪个模型」。"""

from __future__ import annotations

import os

_META: dict[str, dict] = {}


def gguf_meta(path: str) -> dict:
    """→ {"arch": "qwen3", "size_gb": 2.1}；读不出来就返回占位值。"""
    if path in _META:
        return _META[path]
    import struct

    meta = {"arch": "?", "size_gb": 0.0}
    try:
        meta["size_gb"] = round(os.path.getsize(path) / 1e9, 2)
        with open(path, "rb") as f:
            if f.read(4) == b"GGUF":
                f.read(4)
                f.read(8)
                f.read(8)
                for _ in range(12):
                    n = struct.unpack("<Q", f.read(8))[0]
                    key = f.read(n).decode("utf-8", "replace")
                    t = struct.unpack("<I", f.read(4))[0]
                    if t == 8:
                        ln = struct.unpack("<Q", f.read(8))[0]
                        val = f.read(ln).decode("utf-8", "replace")
                    elif t in (4, 5):
                        val = struct.unpack("<i", f.read(4))[0]
                    else:
                        break
                    if key == "general.architecture":
                        meta["arch"] = str(val)
                        break
    except Exception:  # noqa: BLE001
        pass
    _META[path] = meta
    return meta
