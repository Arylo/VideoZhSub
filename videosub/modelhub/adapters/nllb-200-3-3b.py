"""NLLB-200 3.3B（translate）—— nllb

静态信息（仓库 / 文件名 / 匹配规则 / 状态）在 同名的 ``.json``（`runner: nllb`）；
这里放行为：transformers 加载、int8 动态量化、进程内复用、beam/batch 翻译。
"""

from __future__ import annotations

import os
import time
from pathlib import Path

from ...utils import env  # noqa: F401  (模型目录/缓存靠它先初始化)
from ..params import engine_cfg
from ...utils.util import log
from .roles import NLLBAdapter

# 模型在队列里复用：3.3B 光加载就要一两分钟，每个文件都重载受不了
_CACHE: dict = {}


class Adapter(NLLBAdapter):
    """NLLB-200 3.3B"""

    def translate(self, texts: list[str], cfg: dict, src_flores: str, tgt_flores: str) -> list[str]:
        import torch
        from transformers import AutoModelForSeq2SeqLM, AutoTokenizer, logging as hf_logging

        nllb_dir = self.resolve()
        if nllb_dir is None:
            raise SystemExit(f"[错误] 找不到 {self.label}（{self.meta['files'][0]}）")
        nllb_dir = str(nllb_dir)

        hf_logging.disable_progress_bar()
        hf_logging.set_verbosity_error()

        opts = engine_cfg(cfg, self.name, ("num_beams", "batch_size", "max_length", "quantize"))
        torch.set_num_threads(int(opts.get("threads") or 0) or (os.cpu_count() or 4))

        tokenizer, model, quant = self._load(nllb_dir, opts, torch, AutoTokenizer,
                                             AutoModelForSeq2SeqLM)
        tokenizer.src_lang = src_flores
        bos = tokenizer.convert_tokens_to_ids(tgt_flores)

        batch_size = max(1, int(opts.get("batch_size", 8)))
        num_beams = max(1, int(opts.get("num_beams", 2)))
        max_length = int(opts.get("max_length", 400))
        out: list[str] = []
        t0 = time.time()
        with torch.inference_mode():
            for start in range(0, len(texts), batch_size):
                batch = texts[start:start + batch_size]
                inputs = tokenizer(batch, return_tensors="pt", padding=True,
                                   truncation=True, max_length=512)
                tokens = model.generate(**inputs, forced_bos_token_id=bos,
                                        max_length=max_length, num_beams=num_beams)
                out.extend(tokenizer.batch_decode(tokens, skip_special_tokens=True))
                done = min(100.0, (start + len(batch)) / max(len(texts), 1) * 100.0)
                log(f"    NLLB {done:5.1f}%  ({start + len(batch)}/{len(texts)} 句)")
        log(f"  [NLLB] 完成, 用时 {time.time() - t0:.0f}s")
        return out

    def _load(self, nllb_dir: str, opts: dict, torch, AutoTokenizer, AutoModelForSeq2SeqLM):
        """加载（或复用）模型；第一次会做 int8 动态量化。"""
        cached = _CACHE.get(nllb_dir)
        if cached:
            tokenizer, model, n_params, quant = cached
            log(f"  [NLLB] 复用已在内存的模型 ({n_params / 1e9:.2f}B, {quant})")
            return tokenizer, model, quant

        log("  [NLLB] 加载…")
        t0 = time.time()
        tokenizer = AutoTokenizer.from_pretrained(nllb_dir, local_files_only=True)
        model = AutoModelForSeq2SeqLM.from_pretrained(nllb_dir, local_files_only=True)
        model.eval()

        # 3.3B fp32 要 17+ GB 内存、CPU 解码慢；动态量化到 int8 只剩 4~5 GB
        quant = str(opts.get("quantize", "auto")).lower()
        n_params = sum(p.numel() for p in model.parameters())
        if quant == "auto":
            quant = "int8" if n_params > 1.5e9 else "none"
        if quant == "int8":
            log(f"  [NLLB] 动态量化 int8 ({n_params / 1e9:.1f}B 参数)，要一两分钟…")
            model = torch.quantization.quantize_dynamic(model, {torch.nn.Linear}, dtype=torch.qint8)
            model.eval()
        size_gb = sum(f.stat().st_size for f in Path(nllb_dir).rglob("*") if f.is_file()) / 1e9
        model_name = os.path.basename(nllb_dir.rstrip("/" + os.sep))
        log(f"  [NLLB] 就绪 ({time.time() - t0:.1f}s, {n_params / 1e9:.2f}B, {quant}) "
            f"模型={model_name} ({size_gb:.1f}GB)")
        _CACHE.clear()
        _CACHE[nllb_dir] = (tokenizer, model, n_params, quant)
        return tokenizer, model, quant
