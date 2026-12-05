"""运行时参数：某个引擎用哪个文件、多少层上 GPU、prompt / options 是什么。

数据来源只有三处：
    adapters/*.json   静态信息（label / roles / aliases / options / prompt / fallback）
    models_db         本机有没有、能不能用
    运行时 cfg        由 modelhub.apply() 写进去的路径与引擎列表（纯内存，不来自文件）

名字/别名/显示名请直接用 `catalog.canonical()` / `catalog.label()`。
"""

from __future__ import annotations

import os
from pathlib import Path

from ..utils import env
from ..utils.util import log
from . import catalog, resolve


# ── 名字 ─────────────────────────────────────────────────────────────────────
def engine_name(name: str) -> str:
    """别名归一：gemma/gemma3 -> translategemma，hunyuan/hy_mt3 -> hy_mt …

    别名表在各自的 `adapters/*.json` 的 `aliases` 里；不认识的写法原样转小写。
    """
    key = str(name or "").strip().lower()
    return catalog.canonical(key) or key


def engine_label(name: str) -> str:
    """显示名：取适配器 json 的 `label`（如 `Hy-MT3 1.8B`）。"""
    key = engine_name(name)
    return catalog.label(key) if catalog.canonical(key) else (key.upper() if key else "?")


# ── 运行时 cfg ───────────────────────────────────────────────────────────────
def translate_cfg(cfg: dict) -> dict:
    """运行时翻译段（引擎列表、解析好的模型路径…）。"""
    return cfg.get("translate", {}) or {}


def engine_model(cfg: dict, name: str) -> str | None:
    """该引擎解析到的 gguf / 目录（由 modelhub.apply 写入）。"""
    return (translate_cfg(cfg).get("models") or {}).get(engine_name(name))


def clean_model(cfg: dict, name: str) -> str | None:
    """清洗用的模型：llm.clean_models.<引擎> 优先，否则跟翻译用同一个。"""
    ccfg = cfg.get("llm", {}) or {}
    spec = (ccfg.get("clean_models") or {}).get(engine_name(name))
    return spec or engine_model(cfg, name)


def model_path(cfg: dict) -> str | None:
    """默认的文本模型（清洗主力）：运行时 `llm.model` 优先，否则用 catalog 里的 gemma3_4b。"""
    ccfg = cfg.get("llm", {}) or {}
    spec = ccfg.get("model")
    if spec:
        p = Path(env.expand(spec))
        if p.is_file():
            return str(p)
    found = resolve.resolve("gemma3_4b")
    return str(found) if found else None


def resolve_model_file(spec: str | None) -> str | None:
    """运行时路径 -> 真实存在的文件（None = 没有）。"""
    if not spec:
        return None
    p = Path(env.expand(str(spec)))
    return str(p) if p.is_file() else None


def translate_model_for(cfg: dict, name: str,
                        log_missing: bool = True) -> tuple[str | None, str]:
    """(路径, 真正用上的模型名)：临时顶替时，干活的是顶替那个模型，别再记原引擎的。"""
    found = resolve_model_file(engine_model(cfg, name))
    if found:
        return found, engine_name(name)
    alt = catalog.fallback(name)
    if not alt:
        return None, engine_name(name)
    path = resolve.resolve(alt)
    if path:
        if log_missing:
            log(f"  [{engine_label(name)}] 未找到对应 GGUF，临时用 "
                f"{os.path.basename(str(path))} 顶替")
        return str(path), engine_name(alt)
    return None, engine_name(name)


def translate_model(cfg: dict, name: str, log_missing: bool = True) -> str | None:
    """翻译引擎实际用哪个 GGUF。

    缺文件时用适配器 json 里 `fallback` 指定的模型顶替（`translategemma` → `gemma3_4b`），
    不会把整条翻译路断掉；其余引擎缺文件就返回 None（调用方跳过）。
    要同时知道「顶替成了谁」用 `translate_model_for()`。
    """
    return translate_model_for(cfg, name, log_missing)[0]


# ── 每引擎参数 ───────────────────────────────────────────────────────────────
def engine_prompt(cfg: dict, name: str) -> dict | None:
    """专用 prompt（CAT-Translate 只认单句 + 英文语言名）。

    运行时 `translate.prompts.<引擎>`（显式覆盖）→ 适配器 json 的 `prompt` → 无。
    """
    key = engine_name(name)
    spec = (translate_cfg(cfg).get("prompts") or {}).get(key)
    if isinstance(spec, dict):
        return spec
    return catalog.prompt(key)


def engine_layers(cfg: dict, name: str) -> int | None:
    """每个引擎上多少层到 GPU：`llm.gpu_layers.<引擎>` 优先，否则 `llm.n_gpu_layers`。

    核显 / 统一内存的显存总池有限；几个 4B 模型不可能同时驻留，
    所以翻译时「用一条放一条」。
    """
    ccfg = cfg.get("llm", {}) or {}
    per = ccfg.get("gpu_layers") or {}
    key = engine_name(name)
    if key in per:
        try:
            return int(per[key])
        except (TypeError, ValueError):
            return None
    val = ccfg.get("n_gpu_layers")
    return None if val is None else int(val)


def engine_cfg(cfg: dict, name: str, keys: tuple[str, ...],
               section: str = "translate") -> dict:
    """某个引擎自己的运行参数。

    三级回落：运行时 cfg 的 `<section>.<引擎>.*`（显式覆盖）→
    适配器 json 的 `options`（默认值跟着模型走）→ `<section>.*` 平铺（旧写法）。
    """
    key = engine_name(name)
    scfg = cfg.get(section) or {}
    sub = scfg.get(key) or {}
    defaults = catalog.options(key)
    out = {}
    for field in keys:
        if field in sub:
            out[field] = sub[field]
        elif field in defaults:
            out[field] = defaults[field]
        elif field in scfg:
            out[field] = scfg[field]
    return out


def clean_engines(cfg: dict) -> list[str]:
    """参与清洗融合的引擎（顺序 = 融合顺序）。

    首选 `modelhub.apply()` 算好的 `llm.clean_models` 键（已按文件去重：
    gemma3_4b 与「TranslateGemma 顶替位」是同一个 gguf，不会洗两遍）；
    还没 apply 时退回「模型表 role 含 clean ∩ 当前翻译引擎」。
    """
    ccfg = cfg.get("llm", {}) or {}
    have = list((ccfg.get("clean_models") or {}).keys())
    if have:
        return [engine_name(e) for e in have]
    from ..services import models_db

    wanted = {engine_name(e) for e in models_db.clean_engines()}
    return [e for e in (engine_name(x) for x in (translate_cfg(cfg).get("engines") or []))
            if e in wanted]
