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

from ..params import engine_cfg
from ...utils.util import log
from .roles import CometAdapter

_COMET: dict = {"model": None, "key": None, "tried": False}


@contextlib.contextmanager
def _silent_io():
    """把 stdout/stderr 连同文件描述符一起塞进 devnull。

    Lightning / COMET 会直接往原始的 fd 1、2 写横幅，只换 sys.stdout 拦不住。
    """
    import io as _io

    saved = (sys.stdout, sys.stderr)
    sys.stdout, sys.stderr = _io.StringIO(), _io.StringIO()
    devnull = old_out = old_err = None
    try:
        devnull = open(os.devnull, "w", encoding="utf-8")
        old_out, old_err = os.dup(1), os.dup(2)
        os.dup2(devnull.fileno(), 1)
        os.dup2(devnull.fileno(), 2)
    except Exception:  # noqa: BLE001
        devnull = None
    try:
        yield
    finally:
        sys.stdout, sys.stderr = saved
        if devnull is not None:
            try:
                os.dup2(old_out, 1)
                os.dup2(old_err, 2)
            finally:
                for fd in (old_out, old_err):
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
            log(f"  [CometKiwi] 找不到权重（{Path(self.resolve() or 'models') / 'model.ckpt'}），"
                f"本次不做打分择优")
            return None
        if _COMET["tried"] and _COMET["key"] == ckpt:
            return _COMET["model"]
        _COMET.update({"tried": True, "key": ckpt, "model": None})
        log("  [CometKiwi] 加载评分模型…")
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
            log(f"  [CometKiwi] 就绪 ({time.time() - t0:.1f}s)")
            return model
        except Exception as exc:  # noqa: BLE001
            log(f"  [CometKiwi] 加载失败: {exc}")
            return None

    def score(self, pairs: list[tuple[str, str]], cfg: dict,
              batch_size: int = 8) -> list[float] | None:
        """[(原文, 译文)] → 0~1 的分数列表；拿不到模型/打分失败就 None。"""
        model = self.load(cfg)
        if model is None or not pairs:
            return None
        data = [{"src": s, "mt": h} for s, h in pairs]
        t0 = time.time()
        last = None
        for gpus in (0, None):
            try:
                _silence_lightning()
                with _silent_io():
                    result = model.predict(data, batch_size=batch_size, gpus=gpus,
                                           progress_bar=False)
                scores = result.scores if hasattr(result, "scores") else result["scores"]
                log(f"  [CometKiwi] 打分 {len(data)} 条, 用时 {time.time() - t0:.0f}s")
                return [float(s) for s in scores]
            except Exception as exc:  # noqa: BLE001
                last = exc
        log(f"  [CometKiwi] 打分失败: {last}")
        return None
