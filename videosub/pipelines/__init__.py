"""管线集合。

两条**端到端**流程（每条有自己的 process()，入口都是拖放/命令行）：
    standard.py   主流程：模型表里可用的翻译引擎全跑，再择优
    fast.py       快速模式（--fast）：Hy-MT3 + GalTransl + 随机 1，再复译最低 P10 行
    两条共用 steps.py（prepare → load_segments → clean → translate → write_outputs）

`translate_texts()` 的实现在同目录的 `translate.py`（脚手架），
两条「打分入库策略」在 resident.py / batch.py。
    asr.py        VAD → ASR → ForcedAligner                transcribe()
    translate.py  多引擎翻译 + 记忆库 + 打分 + 择优         translate_texts()
    scoring.py    复译目标（polish_targets）/ 补分（fix_scores）
"""

from __future__ import annotations

from . import asr, fast, standard
from .asr import run as transcribe
from .base import Pipeline
from .batch import BatchPipeline
from .resident import ResidentPipeline
from .translate import translate as _translate

__all__ = ["Pipeline", "ResidentPipeline", "BatchPipeline", "choose",
           "plan_for", "process", "translate_texts", "transcribe", "asr"]


def choose(can_resident: bool) -> Pipeline:
    """能常驻 CometKiwi → 逐批管线；否则退化成最后统一评分。"""
    return ResidentPipeline() if can_resident else BatchPipeline()


def plan_for(opts, cfg: dict):
    """按命令行选端到端管线，返回 (模块, engines, polish)。"""
    mod = fast if getattr(opts, "fast", False) else standard
    engines, polish = mod.plan(cfg, opts)
    return mod, engines, polish


def process(src, ctx: dict, opts) -> bool:
    """一条视频走哪条端到端管线（opts.fast 决定）。"""
    mod = fast if getattr(opts, "fast", False) else standard
    return mod.process(src, ctx, opts)


def translate_texts(texts, ctx, src_flores, tgt_flores, src_code, tgt_code,
                    variants=None):
    """多引擎翻译 + 记忆库 + 择优（实现在 translate.py，打分入库策略在这里选）。"""
    return _translate(texts, ctx, src_flores, tgt_flores, src_code, tgt_code,
                      variants=variants, choose=choose)
