"""缓存指纹：引擎组合 / 适配器参数 / 融合策略一变，就重跑清洗与翻译。

指纹只依赖「模型表里可用的引擎」+「各自接口定义（prompt / options / status）」+ 运行时参数，
和配置文件无关。
"""

from __future__ import annotations

import hashlib
import json

from . import catalog
from .params import clean_engines, engine_name, translate_cfg


def _translate_engines(cfg: dict) -> list[str]:
    """这次**真正要跑**的翻译引擎：运行时 cfg 已经定了就用它（--engines / 快速模式的随机组合），

    否则退回模型表里本机可用的。顺序也算指纹的一部分（平分时按列表先后）。
    """
    picked = translate_cfg(cfg).get("engines") or []
    if picked:
        return [engine_name(e) for e in picked]
    from ..services import models_db

    return [engine_name(e) for e in models_db.translate_engines()]


def _clean_engines() -> list[str]:
    """参与清洗融合的引擎（本机模型表为准）。"""
    from ..services import models_db

    return [engine_name(e) for e in models_db.clean_engines()]


def adapter_fp(engines: list[str]) -> str:
    """引擎 + 它自己的 prompt/options/status：这些都写在 adapters/*.json 里。"""
    rows = []
    for name in engines:
        meta = catalog.meta(name) or {}
        rows.append({"name": name,
                     "status": meta.get("status", "ok"),
                     "prompt": meta.get("prompt") or {},
                     "options": meta.get("options") or {}})
    return json.dumps(rows, sort_keys=True, ensure_ascii=False)


def clean_fingerprint(cfg: dict) -> str:
    ccfg = cfg.get("llm", {}) or {}
    cleans = _clean_engines()
    parts = [
        ",".join(cleans),
        adapter_fp(cleans),
        json.dumps(ccfg.get("clean_models") or {}, sort_keys=True, ensure_ascii=False),
        str(ccfg.get("clean", True)),
        str(ccfg.get("clean_fuse", "strict")),
    ]
    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:16]


def translate_fingerprint(cfg: dict) -> str:
    """引擎/模型/融合策略的指纹：一变就用缓存的识别结果重新跑清洗+翻译。"""
    tcfg = translate_cfg(cfg)
    ccfg = cfg.get("llm", {}) or {}
    engines = _translate_engines(cfg)
    cleans = [engine_name(e) for e in clean_engines(cfg)]
    parts = [
        str(tcfg.get("target_lang") or "zh"),
        ",".join(engines),
        adapter_fp(engines),
        json.dumps(tcfg.get("models") or {}, sort_keys=True, ensure_ascii=False),
        ",".join(cleans),
        adapter_fp(cleans),
        json.dumps(ccfg.get("clean_models") or {}, sort_keys=True, ensure_ascii=False),
        str(ccfg.get("clean_fuse", "strict")),
        json.dumps(tcfg.get("prompts") or {}, sort_keys=True, ensure_ascii=False),
    ]
    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:16]
