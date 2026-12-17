# videosub 程序约束

仓库全局协作规范见 [`../AGENTS.md`](../AGENTS.md)；这里是 `videosub` 自己的结构与代码规则。

## 结构（长期约束）

- **入口全在 `cli/`**：每个脚本一对 `<名字>.py` + `<名字>.args.py`。
  argparse 的 `build_parser()` 只写在 `.args.py` 里，脚本用 `cli/_args.py` 的 `parser_for(__file__)` 加载；
  **不要再把 `add_argument` 写回脚本本体**。根目录 `zhsub.py` 只是转发壳（runpy → `cli/zhsub.py`）。
- **分层**：`utils/` 纯逻辑 → `services/` 第三方程序 / DB / 落盘 → `modelhub/`（清单 + 参数 + 模型行为）
  → `pipelines/` 编排。上层依赖下层，不反向；细则见各目录的 `AGENTS.md`。
- **没有配置层**：不要新增 `config/` 或读取配置文件。引擎清单来自模型表（`db sync`），
  模型参数 / prompt 写在 `videosub/modelhub/adapters/*.json` 的 `options` / `prompt`，
  本机差异（数据目录、ffmpeg 位置）只进 `.env`。
- **环境变量只有一个入口**：变量名 / 默认值 / `.env` 加载都在 `videosub/utils/env.py`；
  其它地方一律 `env.get(...)`，不得裸读 `os.environ`。`.env.example` 由 `cli/gen_env_example.py`
  从 `env.SPEC` 生成（改完跑 `--check`）。
- **不要指定具体模型文件**：没有 `ZHSUB_MODEL_*` 这类口子；文件放进 `<ZHSUB_HOME>/models`
  并按适配器 json 的 `pattern` 命名。
- **不落历史上下文**：代码、注释、文档里不出现 `VoiceStudio` / `OmniVoice` 等外部项目名，
  也不写本地机器型号、本地模型文件清单、桌面 `.bat` 路径。路径一律用 `<ZHSUB_HOME>/…`
  描述（绝对默认值只在 `env.SPEC` 与配置文档的总表里写一次）。
- **改完必须验证**（在汇报里贴结果）：`compileall`；`python -m unittest discover -s videosub/tests -v`；
  `cli/` 下各脚本 `--help`、`zhsub --print-models`；
  `python -m videosub.modelhub db list`；缓存指纹（`modelhub/fingerprint.py`）没被无意改变；
  涉及模型/管线的改动再做一次最小冒烟（VAD / 识别 / 翻译 / 清洗各一条）。


文档在 `videosub/docs/`，索引见 [README 的“文档”](../README.md#文档)；测试在 `videosub/tests/`，是平铺的 `test_*.py`。模型目录的身份、slug、解析和指纹规则见 [modelhub/AGENTS.md](modelhub/AGENTS.md)。
