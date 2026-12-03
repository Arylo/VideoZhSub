"""兼容入口：原样转给 `cli/zhsub.py`（桌面 .bat 和历史命令照旧能用）。

真正的入口在 `cli/zhsub.py`（参数定义在同目录的 `zhsub.args.py`）。
用 runpy 执行而不是 import，避免和 `cli/zhsub.py` 同名冲突、也能让 `sys.argv` 原样透传。
"""

from __future__ import annotations

import runpy
from pathlib import Path

TARGET = Path(__file__).resolve().parent / "cli" / "zhsub.py"

runpy.run_path(str(TARGET), run_name="__main__")
