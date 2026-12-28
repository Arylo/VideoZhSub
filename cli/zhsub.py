"""视频 → 中文字幕（命令行入口）。

真正的代码在 ``videosub/`` 包里（分层见 README「代码结构」）。这个文件只做三件事：
把仓库根塞进 ``sys.path``、用同名的 ``zhsub.args.py`` 解析参数、交给 ``pipelines.main`` 跑。

用法:
    python cli/zhsub.py <视频或文件夹> [更多文件...] [--both|--video-only|--srt-only] ...
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]          # 仓库根
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))   # 为了 import _args

import _args  # noqa: E402  （cli/_args.py）
from videosub.utils.log import run_cli  # noqa: E402


def main() -> int:
    opts = _args.parser_for(__file__).parse_args()
    from videosub.pipelines.main import run

    return run(opts)


if __name__ == "__main__":
    raise SystemExit(run_cli(main))
