# 协作规则

## 计划与执行

- 我确认计划 ≠ 批准执行。确认完请**停下**，等我说「开始 / 执行 / 做 P2」这类明确的执行指令。
- 只回答决策点（"用 A 不用 B""目录名可以"）时，仍然停在计划阶段，不要动手改文件。
- 动手前先给：改哪些文件、怎么改、怎么验证。
- 分批任务每批结束停下汇报，等我确认再继续下一批。

## Git

- **commit message 必须先给我二次确认**：把要提交的文件范围和完整 message 打出来，我说 OK 才提交。
  格式（Conventional Commits v1.0.0、`type`/`scope`、正文写什么、提交前检查）见
  [docs/commit.md](docs/commit.md)。
- **`git add` 默认禁止**：任何时候都不要自己 add（包括「为了看 diff」「为了准备提交」），
  只有我明确说「可以 add」才能做。
- **`git commit` 确认后就可以做**：把文件范围和完整 message 贴出来，我说 OK 就直接提交，
  不用再问第二次。
- 其它改变仓库状态的操作要先经我同意：`git config user.*` / `git push` / `git reset` /
  `git update-ref` 等。
- **看差异只用只读命令**（`git status`、`git diff HEAD`）：不要为了比对/看 diff 而 `git add`。
- 如果 git 缺提交身份，只告诉我该执行的命令，由我自己设。
- 回退 / 撤销类操作同样要先给命令和影响范围，我确认后再执行。

## 执行与等待

- **单次等待/`timeout` 最多 180 秒**。需要更长就必须先说明为什么。
- 等待时长要**根据以往日志估算**，不要随手写 500/600：先给一个预估区间，再取不超过 180 的上限。
  参考量级（本机）：GGUF 模型加载 1–5 s；ASR 识别 ≈ 1.5–2.5× 实时；对齐 ≈ 4–8× 实时；
  单句翻译 0.5–1.5 s；NLLB 首次加载（含 int8 量化）1–2 min、之后每句 < 1 s；
  CometKiwi 加载 ≈ 16 s；VAD / 切块冒烟 < 5 s；`db sync` / `modelhub list` < 10 s。
- 超时后**不要盲目重试**：先看已有日志/进度输出（必要时 `python -u` 并写临时文件），
  分清「确实慢」还是「卡死/崩了」再决定怎么做。
- 长任务尽量分步跑、带进度输出；不要一个命令把整套流程跑完才发现卡在第一步。

## 代码结构（长期约束）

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
- **不要指定具体模型文件**：没有 `ZHSUB_MODEL_*` 这类口子；文件放进 `%ZHSUB_HOME%\models`
  并按适配器 json 的 `pattern` 命名。
- **不落历史上下文**：代码、注释、文档里不出现 `VoiceStudio` / `OmniVoice` 等外部项目名，
  也不写本地机器型号、本地模型文件清单、桌面 `.bat` 路径。路径一律用 `%ZHSUB_HOME%`
  描述（绝对默认值只在 `env.SPEC` 与配置文档的总表里写一次）。
- **改完必须验证**（在汇报里贴结果）：`compileall`；`cli/` 下各脚本 `--help`、`zhsub --print-models`；
  `python -m videosub.modelhub db list`；缓存指纹（`modelhub/fingerprint.py`）没被无意改变；
  涉及模型/管线的改动再做一次最小冒烟（VAD / 识别 / 翻译 / 清洗各一条）。
