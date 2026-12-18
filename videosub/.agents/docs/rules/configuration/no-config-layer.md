# 没有配置层

**没有配置层**：不要新增 `config/` 或读取配置文件，行为用代码默认值。引擎清单来自模型表（`db sync`），模型参数 / prompt 写在 `videosub/modelhub/adapters/*.json` 的 `options` / `prompt`，本机差异（数据目录、ffmpeg 位置）只进 `.env`；变量名与默认值只在 `videosub/utils/env.py` 的 `SPEC`，`cli/gen_env_example.py` 生成模板。
