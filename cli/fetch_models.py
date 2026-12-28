"""下载模型（薄壳，清单在 videosub/modelhub/catalog.py）。

Hy-MT3 也走这里：官方已发 GGUF，按普通 GGUF 模型下载（不需要本机转换/量化）。

用法：
    python cli/fetch_models.py                 # 所有启用的翻译引擎（已有的跳过）
    python cli/fetch_models.py hy_mt galtransl # 只下这几个
    python cli/fetch_models.py --all --dry-run  # 只打印计划
    python cli/fetch_models.py hy_mt --force    # 重新下载并覆盖
    python -m videosub.modelhub list             # 看支持哪些模型 / 现在解析到哪个文件
"""

from __future__ import annotations

import importlib
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]   # 仓库根
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _args  # noqa: E402  （cli/_args.py）

from videosub.utils import env

env.set_default(env.HF_ENDPOINT, "https://hf-mirror.com")
if importlib.util.find_spec("hf_transfer") is not None:   # 没装就别开，开了 hub 会直接报错
    env.set_default(env.HF_HUB_ENABLE_HF_TRANSFER, "1")

from videosub import modelhub  # noqa: E402  （REQUIRED_ROLES / role_status 在包 __init__）
from videosub.utils.log import get_logger, run_cli  # noqa: E402

log = get_logger("下载")


def _mod(name: str):
    """按需加载模型子模块；同时尊重测试对模块级同名属性的替换。"""
    override = globals().get(name)
    if override is not None:
        return override
    return importlib.import_module(f"videosub.modelhub.{name}")


def __getattr__(name: str):
    if name in ("catalog", "fetch", "resolve"):
        return _mod(name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def main() -> int:
    args = _args.parser_for(__file__).parse_args()
    catalog, fetch = _mod("catalog"), _mod("fetch")

    names = list(args.engines)
    if args.role:
        roles = [r.strip() for r in args.role.split(",") if r.strip()]
        known = [r for r, _ in modelhub.REQUIRED_ROLES]
        bad = [r for r in roles if r not in known]
        if bad:
            log.error(f"没有这些角色: {', '.join(bad)}"
                      f"（可选: {', '.join(known)}）")
            return 2
        # 一个角色可能有多个模型（翻译就有一堆），全给 fetch 去挑。
        # 这里看的是已启用的适配器，不是本机是否已有文件；缺文件正是要下载的理由。
        by_role = {r: catalog.by_role(r) for r in roles}
        empty = list(dict.fromkeys(r for r in roles if not by_role[r]))
        if empty:
            log.error(f"这些角色没有启用的模型: {', '.join(empty)}")
            return 2
        names = [n for r in roles for n in by_role[r]]
    elif args.all or not names:
        names = catalog.translate_engines()
    unknown = [n for n in names if catalog.canonical(n) is None]
    if unknown:
        log.error(f"catalog 里没有: {', '.join(unknown)}")
        return 2
    names = list(dict.fromkeys(names))
    return 1 if fetch.fetch(names, dry_run=args.dry_run, force=args.force) else 0


if __name__ == "__main__":
    raise SystemExit(run_cli(main))
