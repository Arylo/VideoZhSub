"""管线：主流程（拖放 / 命令行默认走这条）。

引擎 = 模型表（`services/models_db.py`）里本机可用的翻译模型，默认全跑一遍再择优；
不复译；`--polish` 或 `--engines` 仍然可以覆盖。

和 fast.py 的区别只有「用哪些引擎 / 要不要复译」——
具体步骤都在 steps.py（prepare → load_segments → clean → translate → write_outputs）。
"""

from __future__ import annotations

import argparse

from videosub.modelhub.params import engine_label, engine_name
from videosub.services import models_db
from videosub.utils.util import log

from . import steps


def plan(cfg: dict, opts: argparse.Namespace) -> tuple[list[str], dict | None]:
    """返回 (engines, polish)。引擎 = 模型表里本机可用的翻译模型；--engines 仍优先。"""
    if opts.engines:
        return list(cfg.get("translate", {}).get("engines") or []), _cli_polish(opts)
    engines = [engine_name(e) for e in models_db.translate_engines()]
    if not engines:
        raise SystemExit("[错误] 模型表里没有可用的翻译模型（先跑 python -m videosub.modelhub db sync）")
    log("翻译引擎: " + " + ".join(engine_label(e) for e in engines))
    return engines, _cli_polish(opts)


def _cli_polish(opts: argparse.Namespace) -> dict | None:
    if not getattr(opts, "polish", ""):
        return None
    return {"engine": engine_name(opts.polish), "pct": float(opts.polish_pct or 10)}


def process(src, ctx: dict, opts: argparse.Namespace) -> bool:
    """主流程的一条视频：五个阶段走完就出字幕（步骤本身在 steps.py）。"""
    return steps.process(src, ctx, opts)
