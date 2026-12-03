"""加载 `<脚本名>.args.py` 里的 `build_parser()`。

`check_engines.args.py` 这种文件名带点，不能直接 `import`，所以按路径用 importlib 加载；
命令行参数放在脚本旁边，脚本本身只留流程。
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


def parser_for(script: str):
    """script = `__file__`；加载同名 `.args.py` 并返回其中的 build_parser()。"""
    path = Path(script).resolve()
    args_path = path.with_suffix(".args.py")          # cli/x.py -> cli/x.args.py
    if not args_path.is_file():
        raise SystemExit(f"[错误] 缺少命令行参数文件: {args_path}")
    name = f"_{path.stem}_args"
    spec = importlib.util.spec_from_file_location(name, args_path)
    if spec is None or spec.loader is None:           # 理论上不会，但别让调用方拿到 None
        raise SystemExit(f"[错误] 加载不到 {args_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module                        # 按惯例先注册再执行
    spec.loader.exec_module(module)
    return module.build_parser()
