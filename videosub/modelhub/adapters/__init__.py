"""模型适配器注册表：文件名 = label 转 slug（`Hy-MT3 1.8B` → `hy-mt3-1-8b.py`）。

对外 API：
    get(name)              → 适配器实例（没写文件时按 role 用默认实现，并记一笔）
    load(name, cfg, **kw)  → 加载底层对象
    call(name, obj, ...)   → 用它干活
    fetch(name, **kw)      → 下载/转换
    all_names() / missing_files()   → 给 verify 用

模型静态信息（label/repo/files/pattern/status）在**同名的 .json** 里，
这里只有行为；加模型 = 在 adapters/ 下放一对同名文件（.json 静态信息 + .py 行为）。
"""

from __future__ import annotations

import importlib
from functools import lru_cache

from .. import catalog
from .base import Adapter
from .roles import (ASRAdapter, AlignAdapter, CometAdapter, ConvertAdapter,
                    GGUFAdapter, ManualAdapter, NLLBAdapter, VadAdapter)

# role 缺适配器文件时的兜底实现
DEFAULT_BY_ROLE = {
    "asr": ASRAdapter,
    "align": AlignAdapter,
    "vad": VadAdapter,
    "score": CometAdapter,
    "translate": GGUFAdapter,
    "clean": GGUFAdapter,
}

__all__ = ["Adapter", "GGUFAdapter", "ConvertAdapter", "ManualAdapter", "ASRAdapter",
           "AlignAdapter", "VadAdapter", "NLLBAdapter", "CometAdapter",
           "get", "load", "call", "fetch", "all_names", "missing_files"]


@lru_cache(maxsize=None)
def _module(slug: str):
    return importlib.import_module(f"{__name__}.{slug}")


def adapter_class(name: str) -> type[Adapter]:
    key = catalog.canonical(name)
    if key is None:
        raise SystemExit(f"[错误] adapters/*.json 里没有这个模型: {name}")
    slug = catalog.slug(key) or ""
    try:
        return _module(slug).Adapter
    except ModuleNotFoundError as exc:
        if exc.name and exc.name.endswith(slug.replace("-", "_")) or exc.name == "videosub.modelhub.adapters." + slug:
            return DEFAULT_BY_ROLE[catalog.role_of(key)]
        raise


def get(name: str) -> Adapter:
    key = catalog.canonical(name)
    if key is None:
        raise SystemExit(f"[错误] adapters/*.json 里没有这个模型: {name}")
    return adapter_class(key)(key)


def load(name: str, cfg: dict, **kw):
    return get(name).load(cfg, **kw)


def call(name: str, obj, *args, **kw):
    return get(name).call(obj, *args, **kw)


def fetch(name: str, **kw) -> bool:
    return get(name).fetch(**kw)


def all_names() -> list[str]:
    return list(catalog.MODELS)


def missing_files() -> list[str]:
    """catalog 里有、但 adapters/ 下没有对应 slug 文件的模型。"""
    from pathlib import Path

    here = Path(__file__).parent
    out = []
    for name in catalog.MODELS:
        slug = catalog.slug(name) or ""
        if not (here / f"{slug}.py").is_file():
            out.append(f"{name} → {slug}.py")
    return out
