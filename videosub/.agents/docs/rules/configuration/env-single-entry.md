# 环境变量只有一个入口

**环境变量只有一个入口**：变量名 / 默认值 / `.env` 加载都在 `videosub/utils/env.py`；其它地方一律 `env.get(...)`，不得裸读 `os.environ`。`.env.example` 由 `cli/gen_env_example.py` 从 `env.SPEC` 生成（改完跑 `--check`）。
