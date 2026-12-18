# 入口脚本集中在 cli/

**用户命令行入口在 `cli/`**：每个脚本一对 `<名字>.py` + `<名字>.args.py`。argparse 的 `build_parser()` 只写在 `.args.py` 里，脚本用 `cli/_args.py` 的 `parser_for(__file__)` 加载；**不要再把 `add_argument` 写回脚本本体**。根目录 `zhsub.py` 只是转发壳（runpy → `cli/zhsub.py`）。`python -m videosub.modelhub` 的模块 CLI 由 `videosub/modelhub/__main__.py` 自己解析参数，不适用上面的成对规则。
