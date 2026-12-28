# pipelines/ —— 改这里的规则

## 边界

- 本层只决定**谁在什么时候被调用**（顺序、循环、降级、缓存、打分与择优时机）
- 模型行为 → `modelhub/adapters/<模型>.py`；与模型无关的运行时 → `services/`；纯逻辑 → `utils/`
- 反向依赖禁止：`utils/` 不得 import 本层或 `services/`；`services/`、`adapters/` 不得 import 本层

## 不变量（改了就是 bug）

- **没有配置文件**：`cfg` 只是运行时上下文（引擎列表 + 解析好的模型路径），由 `modelhub.apply()` 组装；
  `cfg["translate"]["engines"]` 的来源只能是 `services.models_db.translate_engines()` 或 `--engines`
- 阶段之间只通过 `steps.VideoRun` 传状态；顺序与「每步返回 False = 跳过这条视频」的契约不变
- 步骤内不许重新选引擎、重新解析模型路径（这些在 `main()` 里一次性做完）
- 单引擎/单支路失败 = 这一路没结果（记日志、返回空），不许 `raise` 打断其它引擎和整批
- 打分失败 → 降级为「不定分」，不许中断翻译或写库
- 择优：分数最高胜；**平分按引擎在列表里的先后**（模型表顺序），不要引入别的排序依据
- 指纹（`modelhub/fingerprint.py`）必须覆盖「引擎列表 + 适配器 json 的 prompt/options + 融合策略」，
  新增会影响结果的参数时同步更新它

## 禁止

- 禁在本层写 prompt、加载模型、量化、解析回复（那是适配器的事）
- 禁新增 `config/*.json` 之类的配置层，或把引擎/池子/权重写回文件
- 禁 `print`（用 `utils/log.py` 的 `get_logger(<阶段>)`）、禁跳过阶段直接产文件（写字幕只在 `write_outputs`）
- 禁吞异常：捕获后至少 `log` 一行说明降级成了什么
- 禁在 `plan()` 里加载模型或碰显存（只做「选谁」）

## 必须

- 主管线开跑前两道门禁（都在 `main.run()` 里、早退分支之后、`plan_for` 之前）：
  1. `db_file.prepare()` —— 迁移跑完 + 账本核对（失败就 return 1）
  2. `modelhub.require_roles()` —— VAD / ASR / 对齐 / 清洗 / 翻译 / 评分**各至少一个可用模型**
  （`videosub/modelhub/__init__.py` 的 `REQUIRED_ROLES`；缺哪类报哪类）
- 新管线：`<名字>.py` 实现 `plan(cfg, opts) -> (engines, polish|None)` 与 `process(src, ctx, opts)`，
  再在 `pipelines/__init__.py` 注册；共用步骤写进 `steps.py`
- 日志统一走 `utils/log.py` 的 `get_logger(<阶段>)`：info 写 stdout（标签是阶段），warn/error 写 stderr（标签是级别），文案不再自带方括号标签、符号或缩进层级；进度按整 10% 节流；阶段耗时写 `run.phase`
- 早退优先：已有成品字幕、`--srt-only`、`--no-translate` 等不要白跑模型
- 改完自检：`python zhsub.py --help`、`python zhsub.py --print-models`、`python zhsub.py --memory-report`、`python zhsub.py --fix-scores`、`python cli/check_engines.py --help`
