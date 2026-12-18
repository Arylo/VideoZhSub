# videosub 改完必须验证

**改完必须验证**（在汇报里贴结果）：`compileall`；`python -m unittest discover -s videosub/tests -v`；`cli/` 下各脚本 `--help`、`python zhsub.py --print-models`；`python -m videosub.modelhub db list`；缓存指纹（`modelhub/fingerprint.py`）没被无意改变；涉及模型/管线的改动再做一次最小冒烟（VAD / 识别 / 翻译 / 清洗各一条）。
