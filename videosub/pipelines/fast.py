"""管线：快速模式（桌面上的「视频生成中文字幕-快速.bat」= `--fast`）。

引擎全部来自模型表（`services/models_db.py`），不再有 config 池子：

* 固定主力 = 模型表里 `is_fast=1` 的翻译引擎；从剩下可用的翻译引擎里**等权抽 1 个**
* 表里一个 `is_fast` 都没标（默认）：**等权抽 2 个 + 再抽 1 个，共 3 路**
* 再抽 1 个只复译「当前分数最低的 P10 行」（池子 = 可用引擎 − 已用）

想固定主力：`python -m videosub.modelhub db fast --set hy_mt galtransl`。

和 standard.py 的区别只有「用哪些引擎 / 要不要复译」——
具体步骤都在 steps.py（prepare → load_segments → clean → translate → write_outputs）。
"""

from __future__ import annotations

import argparse
import random

from videosub.modelhub.params import engine_label, engine_name, translate_cfg
from videosub.services import models_db
from videosub.utils.util import log

# 复译「当前分数最低的百分之几」：原 config 的 translate.fast.worst_pct（10）
DEFAULT_WORST_PCT = 10.0

from . import steps


def engine_pool(cfg: dict | None = None) -> list[str]:
    """快速模式的候选池：模型表里本机可用的翻译引擎（顺序 = 表里的顺序）。"""
    return [engine_name(e) for e in models_db.translate_engines()]


def base_engines() -> list[str]:
    """快速模式的固定主力（模型表里标了 is_fast 的）；一个都没标就是空列表。"""
    return [engine_name(e) for e in models_db.fast_engines()]


def fast_engines(cfg: dict | None = None, rng=None) -> tuple[list[str], str | None]:
    """快速模式的引擎：固定主力（DB）+ 等权随机补位。

    返回 (引擎列表, 日志用的那个随机引擎)。
    没有固定主力时补齐到 3 路；有主力时只补 1 路。
    """
    base = base_engines()
    pool = [e for e in engine_pool() if e not in base]
    rng = rng or random.SystemRandom()
    want = 1 if base else 3
    if not pool:
        return list(dict.fromkeys(base)), None
    picks = rng.sample(pool, k=min(want, len(pool)))
    if not base:
        log("  [快速模式] 模型表里没有标 is_fast 的翻译模型，这次随机抽 "
            + " + ".join(engine_label(p) for p in picks)
            + "（用 python -m videosub.modelhub db fast --set <引擎> 固定下来）")
    engines = list(dict.fromkeys(base + picks))
    return engines, picks[0] if picks else None


def fast_polish_engine(cfg: dict | None = None, used: list[str] | None = None,
                       rng=None) -> tuple[str | None, float]:
    """第二路随机：只复译分数最低的 P10 行。返回 (引擎, 百分比)。"""
    used_set = {engine_name(e) for e in (used or [])}
    pool = [e for e in engine_pool() if e not in used_set]
    pct = DEFAULT_WORST_PCT
    if not pool:
        return None, pct
    rng = rng or random.SystemRandom()
    return rng.choice(pool), pct


def plan(cfg: dict, opts: argparse.Namespace) -> tuple[list[str], dict | None]:
    """决定这条管线的引擎与复译：返回 (engines, polish)。命令行 --engines 仍然优先。"""
    if opts.engines:
        return list(translate_cfg(cfg).get("engines") or []), _cli_polish(opts)
    picked, lucky = fast_engines(cfg)
    log("快速模式: " + " + ".join(engine_label(p) for p in picked)
        + (f"（随机抽到 {engine_label(lucky)}）" if lucky else ""))
    extra, pct = fast_polish_engine(cfg, picked)
    polish = None
    if extra:
        polish = {"engine": extra, "pct": pct}
        log(f"        外加 {engine_label(extra)} 复译分数最低的 P{pct:g} 行")
    return picked, polish or _cli_polish(opts)


def _cli_polish(opts: argparse.Namespace) -> dict | None:
    if not getattr(opts, "polish", ""):
        return None
    return {"engine": engine_name(opts.polish), "pct": float(opts.polish_pct or DEFAULT_WORST_PCT)}


def process(src, ctx: dict, opts: argparse.Namespace) -> bool:
    """快速模式的一条视频：五个阶段走完就出字幕（步骤本身在 steps.py）。"""
    return steps.process(src, ctx, opts)
