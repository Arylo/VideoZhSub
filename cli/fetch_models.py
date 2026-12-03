"""下载模型（薄壳，清单在 videosub/modelhub/catalog.py）。

Hy-MT3 也走这里：它是 catalog 里 fetch="convert" 的模型，会自己下载 → 转 F16 →
量化 Q4_K_M（不再有单独的 fetch_hy_mt3.py）。

用法：
    python cli/fetch_models.py                 # 所有启用的翻译引擎
    python cli/fetch_models.py hy_mt galtransl # 只下这几个
    python cli/fetch_models.py hy_mt --step dl # 转换类模型：只下载 safetensors
    python cli/fetch_models.py hy_mt --step conv  # 只转换/量化（tools = 只准备 llama.cpp）
    python cli/fetch_models.py --all --dry-run  # 只打印计划
    python -m videosub.modelhub list             # 看支持哪些模型 / 现在解析到哪个文件
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]   # 仓库根
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _args  # noqa: E402  （cli/_args.py）

from videosub.utils import env

env.set_default(env.HF_ENDPOINT, "https://hf-mirror.com")
env.set_default(env.HF_HUB_ENABLE_HF_TRANSFER, "1")

from videosub.modelhub import catalog, fetch  # noqa: E402


def main() -> int:
    args = _args.parser_for(__file__).parse_args()

    names = list(args.engines)
    if args.all or not names:
        names = catalog.translate_engines()
    unknown = [n for n in names if catalog.canonical(n) is None]
    if unknown:
        print(f"[错误] catalog 里没有: {', '.join(unknown)}", file=sys.stderr)
        return 2
    return 1 if fetch.fetch(names, dry_run=args.dry_run, step=args.step) else 0


if __name__ == "__main__":
    sys.exit(main())
