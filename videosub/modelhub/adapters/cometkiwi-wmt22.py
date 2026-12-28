"""CometKiwi（wmt22）（score）—— cometkiwi

静态信息（仓库 / 文件名 / 匹配规则 / 状态）在 同名的 ``.json``；
这里放行为：加载 COMET 检查点（含 Lightning/tokenizer 的兼容补丁）与打分。
"""

from __future__ import annotations

import contextlib
import os
import sys
import time
from pathlib import Path

from ...utils.log import get_logger
from ..params import engine_cfg
from .roles import CometAdapter

log = get_logger("打分")

_COMET: dict = {"model": None, "key": None, "tried": False}

def _mps_available() -> bool:
    """是否 Apple Silicon 的 MPS 后端（只用于绕开 COMET 在 Mac 上的 DataLoader 坑）。"""
    try:
        import torch

        return bool(torch.backends.mps.is_available())
    except Exception:  # noqa: BLE001
        return False


@contextlib.contextmanager
def _silent_io():
    """把 stdout/stderr 连同文件描述符一起塞进 devnull。

    Lightning / COMET 会直接往原始的 fd 1、2 写横幅，只换 sys.stdout 拦不住。
    """
    import io as _io

    saved = (sys.stdout, sys.stderr)
    sys.stdout, sys.stderr = _io.StringIO(), _io.StringIO()
    saved_fds: tuple[int, int] | None = None
    devnull = None
    try:
        devnull = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
        saved_fds = (os.dup(1), os.dup(2))
        os.dup2(devnull.fileno(), 1)
        os.dup2(devnull.fileno(), 2)
    except Exception:  # noqa: BLE001
        if devnull is not None:
            devnull.close()
        devnull, saved_fds = None, None
    try:
        yield
    finally:
        sys.stdout, sys.stderr = saved
        if devnull is not None and saved_fds is not None:
            try:
                os.dup2(saved_fds[0], 1)
                os.dup2(saved_fds[1], 2)
            finally:
                for fd in saved_fds:
                    try:
                        os.close(fd)
                    except Exception:  # noqa: BLE001
                        pass
                devnull.close()


def _silence_lightning() -> None:
    """Lightning 会往控制台喷一堆横幅，这里把它的 rank_zero_* 全部换成空函数。"""
    import logging

    for name in ("lightning_utilities", "pytorch_lightning", "lightning", "lightning.pytorch"):
        lg = logging.getLogger(name)
        lg.setLevel(logging.CRITICAL)
        lg.handlers = [logging.NullHandler()]
        lg.propagate = False

    def _noop(*args, **kwargs):
        return None

    # 模块级 `from ... import rank_zero_info` 已经绑定了引用，得挨个换；
    # 只碰 lightning 自己的模块，否则会触发 transformers 的惰性导入。
    for name, mod in list(sys.modules.items()):
        if mod is None or not name.startswith(("lightning", "pytorch_lightning")):
            continue
        for attr in ("rank_zero_info", "rank_zero_warn", "rank_zero_debug"):
            fn = getattr(mod, attr, None)
            if callable(fn) and str(getattr(fn, "__module__", "")).startswith(("lightning", "pytorch_lightning")):
                try:
                    setattr(mod, attr, _noop)
                except Exception:  # noqa: BLE001
                    pass


def _patch_torch5_tokenizer() -> None:
    """transformers 5 删了 build_inputs_with_special_tokens，COMET 还在用它拼 src/mt。"""
    try:
        from transformers.tokenization_utils_base import PreTrainedTokenizerBase
        if hasattr(PreTrainedTokenizerBase, "build_inputs_with_special_tokens"):
            return

        def _build(self, token_ids_0, token_ids_1=None):
            bos, eos = self.bos_token_id, self.eos_token_id
            head = ([bos] if bos is not None else []) + list(token_ids_0) + \
                   ([eos] if eos is not None else [])
            if token_ids_1 is None:
                return head
            return head + ([eos] if eos is not None else []) + list(token_ids_1) + \
                   ([eos] if eos is not None else [])

        PreTrainedTokenizerBase.build_inputs_with_special_tokens = _build
    except Exception:  # noqa: BLE001
        pass


class Adapter(CometAdapter):
    """CometKiwi (wmt22)：reference-free 质量评分。"""

    def checkpoint(self, cfg: dict) -> str | None:
        """权重文件：`cometkiwi.ckpt` 优先，否则 models 目录下的默认位置。"""
        opts = engine_cfg(cfg, self.name, ("ckpt",))
        default_dir = Path(self.resolve() or "")
        if not default_dir.name:
            from ...utils import env

            default_dir = env.data_dir("models") / "wmt22-cometkiwi-da"
        ckpt = opts.get("ckpt") or str(default_dir / "model.ckpt")
        if Path(ckpt).is_file():
            return str(ckpt)
        alt = default_dir / "checkpoints" / "model.ckpt"
        if alt.is_file():
            return str(alt)
        return None

    def load(self, cfg: dict, **kw):
        """加载打分模型；加载不了就返回 None（不影响主流程）。"""
        ckpt = self.checkpoint(cfg)
        if ckpt is None:
            log.warn(f"CometKiwi 找不到权重（{Path(self.resolve() or 'models') / 'model.ckpt'}），"
                     f"本次不做打分择优")
            return None
        if _COMET["tried"] and _COMET["key"] == ckpt:
            return _COMET["model"]
        _COMET.update({"tried": True, "key": ckpt, "model": None})
        log.info("CometKiwi 加载评分模型…")
        t0 = time.time()
        try:
            _silence_lightning()
            _patch_torch5_tokenizer()
            from comet import load_from_checkpoint
            import warnings
            with _silent_io(), warnings.catch_warnings():
                warnings.simplefilter("ignore")
                try:
                    model = load_from_checkpoint(ckpt, local_files_only=True)
                except TypeError:                  # 旧版 COMET 参数名不同
                    model = load_from_checkpoint(ckpt)
                model.eval()
            _COMET["model"] = model
            log.info(f"CometKiwi 就绪 ({time.time() - t0:.1f}s)")
            return model
        except Exception as exc:  # noqa: BLE001
            log.warn(f"CometKiwi 加载失败: {exc}")
            return None

    def score(self, pairs: list[tuple[str, str]], cfg: dict,
              batch_size: int = 8) -> list[float] | None:
        """[(原文, 译文)] → 0~1 的分数列表；拿不到模型/打分失败就 None。"""
        model = self.load(cfg)
        if model is None or not pairs:
            return None
        data = [{"src": s, "mt": h} for s, h in pairs]
        t0 = time.time()
        extra: dict = {}
        if _mps_available():
            # comet 2.2.7 的 predict() 在 MPS 机器上会传 multiprocessing_context="fork"，
            # 而 num_workers 默认 = 2*gpus（gpus=0 时就是 0），DataLoader 直接抛
            # ValueError: multiprocessing_context can only be used with multi-process loading。
            # 显式给 num_workers=1 就能跑（一个 loader 进程），分数与原来的单进程路径一致。
            # 只试 CPU：gpus=None 在 2.2.7 的 `if gpus > 0` 上必然 TypeError。
            extra["num_workers"] = 1
        try:
            _silence_lightning()
            with _silent_io():
                result = model.predict(data, batch_size=batch_size, gpus=0,
                                       progress_bar=False, **extra)
            scores = getattr(result, "scores", None)
            if scores is None:      # 老版本返回 dict-like
                scores = result["scores"]
            log.info(f"CometKiwi 打分 {len(data)} 条，用时 {time.time() - t0:.0f}s")
            return [float(s) for s in scores]
        except Exception as exc:  # noqa: BLE001
            log.warn(f"CometKiwi 打分失败: {exc}")
            return None
