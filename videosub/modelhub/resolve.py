"""引擎名 → 磁盘上的真实文件/目录。

优先级：
    1. 调用方给的 override（运行时显式指定，正常流程为空）
    2. models_dir 下按适配器 json 的 pattern 匹配（大小写不敏感；多条命中按量化偏好排序）
    3. 找不到 → None（调用方决定是跳过还是报错）

**没有环境变量入口**：想用某个具体文件，就把它放进 `%ZHSUB_HOME%\models`
并让文件名符合该模型的 `pattern`。

resolve() 只读目录、不联网；下载交给 fetch.py。
"""

from __future__ import annotations

import fnmatch
import os
from pathlib import Path

from ..utils import env
from . import catalog

# 多条命中时的量化偏好（越靠前越优先）；都不匹配就按文件大小降序
QUANT_PREFERENCE = ("q4_k_m", "q5_k_s", "q5_k_m", "q4_k_s", "q8_0", "q6_k", "f16", "q4_0")


def models_dir() -> Path:
    """模型目录：``ZHSUB_HOME/models``（见 videosub/env.py）。"""
    return env.data_dir("models")


def _match(name: str, path: Path) -> bool:
    fn = path.name.lower()
    return any(fnmatch.fnmatch(fn, pat.lower()) for pat in catalog.MODELS[name]["pattern"])


def candidates(name: str, folder: Path | None = None) -> list[Path]:
    """models_dir 下所有匹配该模型的条目，按偏好排好序。"""
    key = catalog.canonical(name)
    if key is None:
        return []
    meta = catalog.MODELS[key]
    root = folder or models_dir()
    if not root.is_dir():
        return []
    found = []
    for entry in sorted(root.iterdir()):
        if meta["kind"] == "dir" and not entry.is_dir():
            continue
        if meta["kind"] == "file" and not entry.is_file():
            continue
        if _match(key, entry):
            found.append(entry)

    def rank(p: Path):
        low = p.name.lower()
        # 期望文件名优先，其次按量化偏好，最后文件大的优先
        exact = low == meta["files"][0].lower()
        pref = next((i for i, q in enumerate(QUANT_PREFERENCE) if q in low), len(QUANT_PREFERENCE))
        try:
            size = p.stat().st_size if p.is_file() else sum(
                f.stat().st_size for f in p.rglob("*") if f.is_file())
        except OSError:
            size = 0
        return (0 if exact else 1, pref, -size)

    return sorted(found, key=rank)


def _check_dir(path: Path, markers: tuple[str, ...]) -> bool:
    return any(any(path.glob(m)) for m in markers)


def resolve(name: str, override: str | None = None, folder: Path | None = None) -> Path | None:
    """返回可用的文件/目录；不可用（不存在、目录不完整）返回 None。"""
    key = catalog.canonical(name)
    if key is None:
        return None
    meta = catalog.MODELS[key]
    if meta.get("status", "ok") != "ok":
        return None

    spec = override
    if spec:
        p = Path(os.path.expandvars(os.path.expanduser(str(spec))))
        if p.exists():
            return p
        # override 写了但文件不在：继续按目录找，不静默失败（调用方会打日志）

    if meta["kind"] == "dir":
        root = folder or models_dir()
        for cand in [root / meta["files"][0], *candidates(key, folder)]:
            if cand.is_dir() and _check_dir(cand, tuple(meta.get("markers", ()))):
                return cand
        return None

    hits = candidates(key, folder)
    return hits[0] if hits else None


def target_path(name: str, folder: Path | None = None) -> Path:
    """fetch 应该把文件放到哪里（`models_dir/<files[0]>`）。"""
    key = catalog.canonical(name)
    if key is None:
        raise SystemExit(f"[错误] catalog 里没有这个模型: {name}")
    return (folder or models_dir()) / catalog.MODELS[key]["files"][0]


def resolve_all(overrides: dict | None = None) -> dict[str, Path | None]:
    """一次性解析所有模型（给 table() / apply() 用）。"""
    overrides = overrides or {}
    return {name: resolve(name, overrides.get(name)) for name in catalog.MODELS}
