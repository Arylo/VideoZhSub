# PLAN-2 统一命令行日志格式（修订计划，替代 PLAN-1）

- 制定时间：2026-12-26T19:12:08+08:00
- Git 基线：intergration/v0.2.0@13efc2（tree 6e0300）
- 工作区：未提交修改 5 项（HEAD tree 不包含）
- 替代计划：[PLAN-1](PLAN-1.md)

## 目标与依据

为 VideoZhSub 本机命令行建立一套统一、人类可读的日志输出，覆盖主管线（父进程与 `--child` 子进程）、`cli/` 下全部脚本（`zhsub`、`doctor`、`migrate`、`check_engines`、`fetch_models`、`gen_env_example`、`sync`）与 `python -m videosub.modelhub` 各子命令（`list`、`verify`、`db list/missing/fast/sync`、`resolve`、`fetch`）。每条本程序自己的输出都是一行记录：`HH:MM:SS [标签] 消息`。只改输出的组织方式，不改业务判断、退出码、数据与缓存。

已与用户确认的口径：

- 普通信息：`18:35:51 [翻译] 消息`，方括号写阶段。
- 警告：`18:35:51 [警告] 消息`；错误：`18:35:51 [错误] 消息`。警告和错误不写阶段，直接用级别作标签。
- 只有普通信息、警告、错误三级；不设调试级，不新增 `--verbose` / `--quiet` 之类开关或环境变量；默认全部输出。
- 普通信息写 stdout（主管线、子进程、报表命令都在内）；警告和错误写 stderr。每条写后 flush，保证交错顺序。
- 报表命令（doctor、migrate --status/--check、check_engines、--print-models、--memory-report、modelhub list/verify/db/resolve/fetch 等）的表格与摘要也逐行改成统一日志行；`modelhub list --json` 的机器可读 JSON 保持原样写 stdout。
- 只统一本程序自己的输出：第三方库（crispasr/llama.cpp、torch、transformers、comet、NLLB 等）与 ffmpeg 的原始输出不定制格式、不改静默/捕获逻辑，它们造成的失败仍由本程序的错误行说明。argparse 的 `--help` 与参数错误文本属命令行接口文本，不改成日志行；测试输出、云端 Worker 日志、ticket/milestone 工具也不在范围内。
- 目标版本 v0.2.0：v0.2.0 里程碑 PLAN-2 把 VZS-14 列为日志基础单，VZS-15（同步与翻译流程日志）依赖它并沿用同一格式与 helper。

依据：工单 VZS-14「统一命令行日志格式」；v0.2.0 里程碑 PLAN-2（本次修订同步创建，取代里程碑 PLAN-1 中日志相关的旧口径）。现状约 35 个文件、300 余处 `print`/`log` 调用，没有共享日志模块；横幅（`hr()` 的 `===`）、空行、缩进与前缀（`[错误]`、`[失败]`、`[跳过]`、`[清洗]`、`⚠`、`✔`、`[1/3]`）混用，警告与普通信息无法从格式上区分。

本次 PLAN-2 相对 PLAN-1 的修订：

- 历史迁移文件（`videosub/migrations/` 下全部已存在文件，含 0001/0003/0005）绝不修改，保留 `up(conn, log)` 可调用契约；旧迁移文案经 `Logger.__call__` 归一化输出，不要求它们改成 `log.info`。
- `log` 注入参数明确分两类契约：输出型（`None` → 默认阶段 logger）、静默型（`None` → 不输出）；不再统一“None 取阶段 logger”。
- 顶层边界与子进程的退出码写清楚：传播到 `run_cli` 的 `KeyboardInterrupt` → 130；`_run_child` 内已捕获的 `KeyboardInterrupt` → `return 130`、父进程计失败继续、最终退出码 2 不变。
- 明确报表豁免（argparse 帮助/用法、第三方与 ffmpeg 原始输出、`--json` 机器输出）只适用于本程序写出的日志行正则。
- 测试清单细到文件与行段，并明确 `test_fetch.py` 是回调协议改写而非流捕获。
- 同步相关日志（`sync_remote.py`、`cli/sync.py`）的级别逐类写明：配额提示三行为警告，非 0 失败出口与失败汇总为错误。
- 范围澄清：VZS-15 目标版本仍为「未排期」、里程碑派生清单当前 6 张，属范围待确认事项，本计划不改目标版本（见「待确认事项」）。

## 详细方案

### 1. 新增共享模块 `videosub/utils/log.py`

- 阶段词表（固定）：`启动`、`视频`、`识别`、`清洗`、`翻译`、`打分`、`择优`、`字幕`、`烧字幕`、`报告`、`模型`、`下载`、`数据库`、`迁移`、`记忆`、`同步`、`体检`、`环境`、`清理`。`get_logger(stage)` 只接受词表内的阶段（不存在抛 `ValueError`）；扩展词表须同步更新文档。
- `Logger` 绑定一个阶段，提供 `info(msg)`、`warn(msg)`、`error(msg)`；`__call__(msg)` 等同 `info`，用于兼容迁移脚本按回调调用 `log(...)`；`silent()` 返回丢弃全部输出的 Logger。`Logger` 只接受 str 消息（非 str 转 `str`）。
- 行格式：
  - `info` → `HH:MM:SS [<阶段>] <消息>`，写 `sys.stdout`；`warn` → `HH:MM:SS [警告] <消息>`，写 `sys.stderr`；`error` → `HH:MM:SS [错误] <消息>`，写 `sys.stderr`。
  - 时间取该行写出时的本地时间，24 小时制、时/分/秒补零；一行只取一次；不输出日期与毫秒。
- 消息归一化：
  - 去首尾空白；空消息不输出。
  - 消息含换行时按行拆成多条同级别记录（traceback、配额提示三段等），每行各取当前时间、保留原文内容（traceback 每行带 `[错误]` 前缀）；保证一条记录只有一个时间加一个标签。
  - 新代码调用点负责去掉旧文案里的 `[错误]`、`[失败]`、`[跳过]`、`[清洗]`、`[翻译]`、`[模型表]`、`[模型]`、`[复译]`、`[同步]`、`[NLLB]` 等标签或 `⚠`/`✔` 符号，改由 logger 的阶段或级别承担；引擎名、角色名、文件名、百分比等对象名留在消息正文（如 `Hy-MT 就绪` 不再带方括号标签）；旧的 `[1/3]` 步骤编号改成正文 `1/3` 写法；去掉内部靠前导空格的两级缩进，层级改用文字表达（例如“跳过：清洗模型未变”）。
  - 历史迁移脚本（0001、0003 等）的固定文案改不了：`Logger.__call__` 在转 info 前，若消息以旧 `[迁移]` 前缀（允许先有空白）开头则去掉该前缀，其余按 info 输出；`format_line` 本身不做标签猜测。这样 `python cli/migrate.py` 的输出仍是单标签 `HH:MM:SS [迁移] 老库结构先改名 …`。
- 写入口：
  - 三级共用同一写入口；输出流在调用时取当前 `sys.stdout` / `sys.stderr`（重定向与测试替换可用）；每条写后 flush；模块级锁串行化单行写入，多线程下不交错。
  - 保留现有 `UnicodeEncodeError` 降级替换（按流编码 `errors="replace"`，GBK 控制台不因符号崩掉）。
  - 提供纯函数 `format_line(level, stage, message, when)` 供单测；`when` 由调用方传入固定时间。
- `run_cli(main)` 顶层边界：
  - 所有入口的 `if __name__ == "__main__"` 改成 `raise SystemExit(run_cli(main))`（`cli/*.py`、`videosub/modelhub/__main__.py`）。
  - 业务代码 `raise SystemExit("…")` 字符串消息 → 去掉旧 `[错误]` 前缀后以 `[错误]` 逐行写 stderr，退出码 1（字符串 SystemExit 原本即 1）。
  - 整数 `SystemExit`（含 argparse 的 2）或 `None` 原样退出，不重复打印；正常返回值原样返回。
  - 传播到 `run_cli` 的 `KeyboardInterrupt` → `[警告] 已中断`，退出 130。
  - 父进程 `_run_child` 内已捕获的 `KeyboardInterrupt` → `[警告] 已中断`，`return 130` 不变；父进程照旧计一次失败并继续其它视频，最终退出码 2 不变（两条路径分别用行为测试覆盖）。
  - 其它未捕获异常 → `[错误] <异常类型>: <消息>` 加 traceback 逐行（都带 `[错误]` 前缀），退出 1。
- `videosub/utils/util.py`：删除 `log()`、`hr()` 与无人调用的 `_init_console()`；进度、表格渲染等保留。同步改 `videosub/utils/AGENTS.md`、`videosub/services/AGENTS.md`、`videosub/db/AGENTS.md`、`videosub/pipelines/AGENTS.md` 中「用 util.log」「日志带阶段前缀和两级缩进」的表述，统一指向 `utils/log.py` 的 `get_logger`。`videosub/utils/text.py`（zhconv 降级）与 `util.py:93` 的遗留 `util.log` 改相应阶段 logger（警告）。
- `hr()` 的横幅与空行取消，改成普通阶段行（例：`18:35:51 [视频] ■ name.mp4`、`18:35:51 [报告] 完成: 成功 2 个 / 失败 0 个, 总用时 3:12`）。

### 2. 级别判定标准与样例

- 普通信息：正常流程、进度与结果、报表里通过或正常的行。例：`18:35:51 [翻译] 翻译 30.0% (12/40 句)`、`18:35:51 [识别] 识别完成: 42 段（对齐前）…`、`18:35:51 [字幕] 字幕: out.zh.srt（已用新结果覆盖旧字幕）`、`18:35:51 [报告] 完成: 成功 2 个 / 失败 0 个, 总用时 3:12`。
- 警告：可继续、但需注意的降级、跳过、回退或失败兜底。例：`18:35:51 [警告] Hy-MT 显存不够，改用 CPU`、`18:35:51 [警告] 跳过：不是视频文件 a.txt`、`18:35:51 [警告] 模型文件不存在，跳过：GalTransl…`、`18:35:51 [警告] 打分失败，本轮保留待补分译文`、`18:35:51 [警告] 本机模型表同步失败，继续使用已有记录：…`、`18:35:51 [警告] 还有 3 条没分数，跑一次 --fix-scores 补上`。
- 错误：让当前命令或当前视频失败的事项，以及最终失败结论。例：`18:35:51 [错误] 不认识的引擎: bogus`、`18:35:51 [错误] 数据库启动检查失败：…`、`18:35:51 [错误] 所有翻译引擎都不可用`、`18:35:51 [错误] name: ffprobe 打不开该文件…`、`18:35:51 [错误] 有需要处理的项目：ffmpeg`、`18:35:51 [错误] name: 失败…`。
- 报表：通过/正常的行是普通信息（带阶段）；列出的问题项是警告（doctor 的缺失项、verify 的配置问题/缺失/孤儿文件等）；`check_engines` 每个模型的失败行是错误；让退出码非 0 的总结是错误。全通过总结 `[体检] 体检通过: …` 为信息。
- 同步（`videosub/pipelines/sync_remote.py`、`cli/sync.py`）：
  - `quota_notice()` 仍是返回三行纯文本的函数（内容与现有测试断言一致，不带时间戳）；`quota_notice_once()` 通过 `warn(quota_notice())` 输出：三行各是一条 `[警告]` 行写 stderr、各取当前时间、同进程最多一次；`quota_notice_once` 仍受 `_NOTICE_LOCK` 保护（线程安全测试改为对 stderr 捕获或对 Logger.warn 打桩）。
  - `_log_stop`：`QuotaExceededError` → `warn`：`{what}：{exc}；本轮不再推送`；`_SyncLockError` → `warn`：`{what}未完成，同步锁不可用（{exc}）；{after}`；其它异常 → `error`：`{what}失败，本轮不再推送：{type}: {exc}`（这类异常在 `cli/sync.py` 中令 `failed=True` → 退出码 1，是失败；配额/锁只令本轮停手）。`sync_remote` 里其余 `[同步]` 行（拒绝、冲突提示）为 `info`。
  - `cli/sync.py`：`不认识的翻译模型: {raw}`（返回 2）、`未配置 ZHSUB_SYNC_URL / ZHSUB_SYNC_TOKEN，跳过同步`（返回 2）、`记忆库没打开，跳过`（返回 1）、`启动同步失败；本次不推送…`（返回 1）、`手动同步未执行：…`（返回 1）全部 `error`；成功汇总 `推送 line X 行、tr Y 行；收尾 best 拉取 Z 行` → `[同步]` 信息；`failed=True` 的带后缀汇总 → `error`（命令以 1 退出，失败结论必须是错误）。
  - `quota_notice_once` 的兜底输出不因失败汇总变级别：它始终是 `[警告]` 三行。
- 逐处按语义判定，不按旧前缀机械映射；`warn` / `error` 不带阶段参数。

### 3. 各入口与模块的落点

| 位置 | 阶段 | 改法 |
|---|---|---|
| `pipelines/main.py` | `启动` / `视频` / `报告` / `数据库` / `模型` | 启动摘要、模型与队列信息、子进程拉起改 `[启动]`；每个视频标题、跳过改 `[视频]`；完成汇总改 `[报告]`；`db_file.prepare`、`modelhub.require_roles`、`model_db.sync` 失败走对应级别；`traceback.print_exc()` 改成 `error(traceback.format_exc())` 逐行输出；进程内分支 `except SystemExit as exc: log(str(exc))` 改 `error(str(exc))`；`_run_child` 非 0 返回、异常与 `KeyboardInterrupt` 按级别（中断 → 警告、return 130）；`hr` 改 `[视频]`/`[报告]` 行 |
| `pipelines/steps.py` 及 `asr.py`、`clean.py`、`translate.py`、`scoring.py`、`best.py`、`report.py`、`fast.py`、`standard.py`、`resident.py`、`sync_remote.py` | 各自阶段（同步=同步） | 模块级 `get_logger(阶段)`；`steps.py` 按所在步骤取 `[识别]` / `[清洗]` / `[翻译]` / `[择优]` / `[字幕]` / `[视频]`；保留现有 10% 节流进度，改成普通 `info` 行，不新增原地刷新进度条；`hr` 调用换成 `[视频]` / `[报告]` 行；`report.py` 的 `log("")` 空行删除，`_render_table` 多行边框表格逐行改 logger info（不保留空行/前导缩进，允许压平成行文字，合计/注释行同样统一）；`sync_remote.py` 按第 2 节同步规则 |
| `services/llm.py` | 调用方决定，默认 `[模型]` | `LocalLLM.__init__`、`get_llm` 的 `log=print` → `log=None`（None 取 `[模型]` logger，输出默认开）；`translate.py` 传 `[翻译]`、`clean.py` 传 `[清洗]`；`check_engines` 传 `silent()`；消息里的 `[label]` 括号并入正文；显存不足改 CPU、会话重开、单批失败用警告，进度与就绪用信息 |
| `services/media.py`、`subtitles.py`、`memory.py`、`models_db.py`、`work_lock.py` | `烧字幕` / `字幕` / `记忆` / `同步` / `模型` / `清理` | 改用对应阶段 logger；渲染与烧字幕进度仍为普通信息；`SystemExit` 消息去掉旧 `[错误]` 前缀（由入口加级别）；`memory.py` 的 `SystemExit` 去前缀；`models_db` 的 `sync(log=None)` 见第 4 节 |
| `videosub/adapters/nllb-200-3-3b.py`、`videosub/adapters/cometkiwi-wmt22.py`、`videosub/modelhub/adapters/roles.py` 及 `modelhub/adapters/*` 的日志部分 | `翻译` / `打分` / `下载` | 加载、进度、打分、下载计划改成 logger 行；已有静默捕获（`_silent_io`、fd 捕获、`warnings` 过滤）不动；`[NLLB]` 等标签并入正文 |
| `db/sqlite.py`、`db/migrate.py`、`videosub/migrations/` | `数据库` / `迁移` | `videosub/migrations/` 任何文件都不修改（见第 4 节）；`db/sqlite.py`、`db/migrate.py` 的 `log=None` 保持静默语义，注入参数用 Logger 时调 `.info`；`cli/migrate.py` 与 `pipelines/main.py` 显式传阶段 Logger；`up(conn, log)` 的可调用契约与 `_quiet` 不动；摘要与失败行按级别 |
| `modelhub/fetch.py`、`download.py`、`__init__.py`、`catalog.py`、`resolve.py`、`modelhub/adapters/base.py`、`modelhub/adapters/roles.py`、`modelhub/__main__.py` | `下载` / `模型` / `数据库` | 输出型 `fetch`/`hf_file`/`hf_snapshot` 的 `log=print` 改 `log=None` → 默认 `[下载]` logger（见第 4 节）；`catalog` / `resolve` / `require_roles` 的 `SystemExit` 去掉旧前缀；`modelhub/__main__.py` 的 `db sync` 显式传 Logger，`list`/`verify`/`db list/missing/fast`/`resolve`/`fetch` 输出改日志行；`list --json` 分支继续 `print(json.dumps(...))` 原样写 stdout；字段保留，列对齐改为行内文字（如 `hy_mt role=translate 状态=OK …`）；`modelhub` 无子命令的 `ap.print_help(); return 2` 保持帮助文本原样 |
| `cli/doctor.py`、`cli/check_engines.py` | `体检` | 表格压平成日志行（每项一行，保留 OK/缺失、名称与关键数值）；section 标题改普通行；`check_engines` 的 `log=lambda *_: None` 改 `silent()`；`[OK]`/`[FAIL]` 标签改正文“通过/失败”，失败行 `error`、通过行 `info`；`print("\n体检通过: …")` → `[体检] 体检通过: …`（空行去掉）；`doctor` 问题项警告、让退出码非 0 的结论错误；退出码不变 |
| `cli/migrate.py` | `迁移` | `--status` / `--check` 每行一个迁移状态改成日志行；执行路径的迁移输出与汇总统一；`db.prepare(path, log=print)` 改显式 `[迁移]` Logger；失败改 `[错误]`；退出码不变 |
| `cli/fetch_models.py`、`cli/gen_env_example.py`、`cli/sync.py` | `下载` / `环境` / `同步` | 全部行改成统一格式（`[ok]`、`[写入]`、`[不一致]` 等字样并入正文或去掉），错误走 `error`；`sync.py` 按第 2 节同步规则；退出码不变 |
| `cli/_args.py`、`cli/zhsub.py` 及各入口的 `__main__` | — | `_args` 的 `SystemExit` 文本去掉旧前缀；入口包 `run_cli`；argparse 的帮助与用法保持原样（`--help`、参数错误、`modelhub` 无子命令的 help） |

补充约束：

- 子进程 `--child` 与父进程走同一套模块与入口，不另设日志格式；子进程的 stdout/stderr 仍被父进程继承。
- 任务推进保持“每条一行、写完即刷”。循环里的进度按原节流频率输出，每条一个时间；不引入 `\r` 覆盖行、进度条库或后台线程。
- 业务错误原本通过 `SystemExit` 文本上抛的，继续上抛，由上层或 `run_cli` 统一变成错误行；已经 `return` 非 0 的路径不改成抛异常，退出码全部保持原值。
- `SystemExit` 消息、`log` 文案中的旧 `[错误]` / `[失败]` 前缀逐个去掉，不留双重标签；`run_cli` 捕获字符串 `SystemExit` 时也先去掉旧 `[错误]` 前缀。
- 日志迁移不改变业务逻辑与分支条件（包括 `sync_remote` 的停手标志、重试与返回码）；`quota_notice()` 的文本内容不改。

### 4. `log` 注入参数的两类契约与历史迁移

| 函数（现状 → 新契约） | 新契约 |
|---|---|
| `services/llm.py`：`LocalLLM.__init__(cfg, log=None, path=None, role="")`、`get_llm(cfg, log=None, ...)`（旧默认 `print`） | 输出型：`None` → `get_logger("模型")`；接受 Logger；`translate` 传 `[翻译]`、`clean` 传 `[清洗]`、`check_engines` 传 `silent()` |
| `modelhub/fetch.py`：`fetch_one(name, log=None, dry_run=False, force=False)`、`fetch(names, log=None, ...)`（旧默认 `print`） | 输出型：`None` → `get_logger("下载")`；只接受 Logger |
| `modelhub/download.py`：`hf_file(meta, log=None, force=False)`、`hf_snapshot(meta, log=None, force=False)`（旧默认 `print`） | 输出型：同上，默认 `[下载]` |
| `modelhub/adapters/base.py`：`fetch(self, log=None, dry_run=False, force=False)`；`modelhub/adapters/roles.py` 同名 `fetch`（旧默认 `print`） | 输出型：同上，默认 `[下载]` |
| `modelhub.apply(cfg, log=None)` | 静默型：保持 `None` = 不输出；需要输出的调用方显式传 Logger（`main` 的 `--print-models` 自行打印/传 logger；`check_engines` 传 `silent()`） |
| `services/models_db.py`：`ModelTable.sync(self, log=None)`、模块 `sync(path=None, log=None)`（内部 `if log:`） | 静默型：保持 `None` = 不输出；`modelhub/__main__.py` 的 `db sync` 显式传 `get_logger("模型")` 或 `"数据库"`；内部 `log(...)` 改 `log.info(...)`（调用前 `if log` 保留） |
| `db/sqlite.py`：`connect(path, log=None)`、`prepare(path, log=None)`、`Store(path, *, soft=False, log=None)`；`db/migrate.py`：`run(conn, log=None, ...)`、`_apply(conn, path, sha, log)`（旧内部 `if log: log(...)`） | 静默型：保持 `None` = 不输出；调用方要输出时显式传 Logger（`cli/migrate.py` 传 `[迁移]`；`pipelines/main.py` 传显式 `db_file.prepare(log=...)`/`Store(..., log=...)`）；内部改 `log.info(...)` |
| `videosub/migrations/0001_prepare_legacy.py:41`、`0003_import_legacy.py:167` 等 `up(conn, log)` | **不得修改这些文件**；`log` 始终是可调用对象（`Logger` 或 `migrate._quiet`）：`migrate._apply` 只在调用 `up` 时 `up(conn, log or _quiet)`；`Logger.__call__` 转 info 并去掉冻结文案里的旧 `[迁移]` 前缀；`_quiet` 原样吞掉参数（不调 `.info`） |
| `services/memory.py` | 不新增 `log` 参数 |

- 结论：`None` 的含义按函数而定——输出型（llm、fetch、download、adapters.fetch）默认输出；静默型（db 层、模型表 sync、modelhub.apply）默认静默。两类都不得把 `log=None` 当“打印到 stdout”的旧回调语义，也不得删掉静默型现有的 `if log:` 门禁。
- 除迁移 `up(conn, log)` 保留“传任意可调用对象”的旧协议外，新代码只传 Logger 或 `None`；调用点旧写法一律改掉：`log=print`、`log=lambda *_: None`、`log=logs.append`、局部 `def log(msg): logs.append(msg)`、`mock.patch(... "log", side_effect=...)`。测试可用带 `info/warn/error` 的桩对象（或用 `get_logger` + 重定向流）。
- 旧 `videosub/migrations/` 中的 `log("…")` 调用保持原字面内容不动；这是历史迁移 SHA 账本的一部分，改了会导致启动报错。
- `db/migrate.py` 顶部注释里的 `up(conn, log=print)` 只是说明文字，可以改成 `up(conn, log)`，不改迁移文件本身。

### 5. 文档与测试

- `videosub/docs/usage.md` 新增「命令行日志」一节：三级样例、stdout/stderr 去向、阶段词表、级别语义、报表与 `--json` 例外、argparse/第三方边界、同步配额提示三行警告。核对并更新文档里引用的旧日志原文（`usage.md`、`troubleshooting.md`、`models.md`、`memory.md` 等）。
- 新增 `videosub/tests/test_log.py`：
  - `format_line` 三级黄金样例（固定时间）：`18:35:51 [翻译] …`、`18:35:51 [警告] …`、`18:35:51 [错误] …`；无日期/毫秒；时间补零。
  - 流向：info 只到 stdout，warn/error 只到 stderr；重定向流后仍生效；写后 flush；多线程写单行不交错。
  - 归一化：多行 → 同标签多行、空消息丢弃、首尾空白去掉；`Logger.__call__` 去掉旧 `[迁移]` 前缀；旧 `[错误]` 前缀由调用点去掉的回归。
  - 词表：未知阶段抛 `ValueError`；`silent()` 不输出；`__call__` 等同 info。
  - `run_cli`：字符串 `SystemExit` → 错误行 + 退出码 1；整数 `SystemExit(2)` → 无额外输出、2；未捕获异常 → 错误行 + 逐行带标签 traceback + 1；`KeyboardInterrupt` → `[警告] 已中断` + 130；正常返回值原样。
  - `_run_child`（或等价父进程处理）捕获 `KeyboardInterrupt` 的行为测试：输出 `[警告] 已中断`、返回 130、父进程计一次失败并继续其它视频、最终退出码 2。
  - 代表性报表：`modelhub list --json` 的 stdout 仍可 `json.loads` 且无日志前缀；`modelhub list` / `verify`、`doctor`、`migrate --status`、`zhsub --print-models` 的 stdout 每行匹配 `^\d{2}:\d{2}:\d{2} \[[^]]+\] .+$`（标签为词表阶段），错误只出现在 stderr（mock 固定环境数据）。
  - 报表豁免：argparse `--help`/用法错误、`modelhub` 无子命令的帮助、第三方/ffmpeg 原始输出与 `--json` 机器输出不属于日志行，验收正则只适用于本程序 logger 与 `run_cli` 写出的行；不靠放宽正则掩盖漏迁移。
  - 约定守卫：用 AST 扫 `cli/` 与 `videosub/`（排除 tests、`utils/log.py` 的写入口与 `modelhub/__main__.py` 的 `--json` print）不得直接调用 `print(`；不得再出现对已删 `util.log` / `hr` 的引用；检查旧前缀不再作为消息开头。
- 既有测试修订清单（逐文件，按新流向与新格式，断言强度不降低）：
  - `test_fetch.py`（**回调协议改写，非流捕获**）：约 20 处用例把 `logs.append` / `print` / 局部 `def log(msg)` / `lambda` 当 `log` 参数并断言旧 `[skip]` / `[plan]` / `[fail]` / `ALL DONE` 文案（如 :20-26、:28-40、:42-54、:56-68、:78-103、:111-118、:121-145、:147-166、:168-184、:186-202、:204-224 等）。改为传真实 `Logger` 并 `redirect_stdout`/`redirect_stderr` 捕获（或带 `info/warn/error` 的 stub 校验转发），不再断言旧方括号标签，改为断言语义化新文案（如下载计划、跳过原因、失败摘要、最终统计）；`mhcli.main(["fetch", ...])` 处 mock 的 `assert_called_once_with(log=...)` 去掉 `log=` 关键字（新默认 `None`），仍保留“未传 log”的验证。原覆盖场景（空列表、已存在跳过、dry-run/force 计划、下载成功/失败/最终汇总、校验等）不得减少。
  - `test_sync_isolation.py`：:528-553、:562-582、:593-606、:616-628、:630-646 用 `redirect_stdout(out)` 捕获 `_run_main` 输出并断言 `quota_notice()` 出现一次及位于 `完成:` / `没有需要处理的视频` 之后，还断言 `[同步] 推送 tr:…：D1…本轮不再推送`、`[同步] 启动同步：D1…（读取配额）…`。改为同时重定向 stdout 与 stderr：配额提示三行断言在 stderr（每行 `^\d{2}:\d{2}:\d{2} \[警告\] ` 开头、消息分别等于 `quota_notice().splitlines()` 三项、整体只出现一次），出现顺序与 stdout 的完成行按合并输出或分别记录的时间比较；不再断言 `[同步]` 前缀的配额行；其它信息行用正文匹配。
  - `test_sync.py`：:1322-1337、:1351-1359、:1386-1399、:1415-1421、:1431-1439、:1454-1462、:1484-1518（`_log_stop` 直接调用、`quota_notice_once`、`_reset` 后状态、重复提示计数、`_log_stop(..., RemoteError("boom"))` 文案）、:1601-1641、:1714-1744、:1770-1785（`count("[同步] 推送 tr:m1：")==1`）、:1799-1831（锁失败日志与 `count("[同步]")==1`）、:1846-1855 改为同时捕获两条流：`[警告]`/`[错误]` 行去 stderr，断言用消息正文、正则与出现次数/顺序；`:1467-1480` 对 `quota_notice()` 纯文本内容的断言保留（函数仍返回原文）。`:1520-1547` 的线程安全用例把 `mock.patch.object(sync_remote, "log", side_effect=fake_log)` 改为对 stderr 或 `Logger.warn` 的捕获，断言三次配额提示只出一次。`:1559-1641` 等真实线程用例中的 `redirect_stdout(out)` 同样需覆盖 stderr 的配额行。
  - `test_db.py`：doctor 用例（:1370-1446）的 `_run` 只捕获 stdout，需同时捕获 stderr：:1382-1387 缺失项、:1408-1432 探针失败与总结在 stderr；:1389-1393 全通过“体检通过”为 info 仍在 stdout；:1400-1414 静默探针用例的两条流都捕获。CheckEnginesCli（:1459-1532）已同时捕获 out+err（:1480），更新 :1492 的 `"[FAIL]"`、:1502 的 `assertIn("[FAIL]", out)`、:1508 的 `"pending"`、:1523 的 `"跳过"`、:1532 的 `"[错误] hy_mt"` 等旧文案断言为新格式（失败行 `[错误]` 在 err 部分、通过/跳过为 info）；退出码与 `record_check` 调用断言不变。migrate 用例（:1250-1340、:1470-1520、:1560-1620）按新流向捕获 out/err，:1514 `redirect_stderr` + `assertRaises(SystemExit)` 的 argparse 2 行为不变（帮助/用法保持原样）；:1492、:1502 的 `[FAIL]`/旧标签同理。
  - `test_best.py`（:466 `mock.patch("sys.stdout", ...)`）与 `test_platform.py`（:206-207 子进程 `capture_output` 读 stderr）：捕获方式按新流向调整，断言保留。
  - **不用改**的迁移协议回归：`test_model_file_migration.py`（:40、:48、:51、:62 传 `lambda *_: None` 给合成 `up`）与 `test_db.py:155`（`def up(conn, log=print)`）——`up` 的 `log` 仍是可调用对象，`migrate.run(conn, log=None)` 仍传 `_quiet`，这些测试应原样通过；另加一条“旧迁移文件内容/SHA 未被修改”的验收检查。
- 统一做法：凡因旧流向而断言旧前缀的测试，改成重定向两条流（用 `contextlib.redirect_stdout` 与 `redirect_stderr`，或用 `ExitStack`），断言基于消息正文与级别/标签，取消息时可去掉时间戳前缀；不删除断言、不放宽到只检查非空。

## 实施步骤

1. 基础：新增 `videosub/utils/log.py`（格式、三级、阶段词表、`run_cli`、`silent`、`format_line`、`Logger.__call__` 迁移前缀归一化）与 `videosub/tests/test_log.py`；不动调用点与迁移文件。跑新单测。
2. 迁移主管线：`pipelines/`、`services/`、`modelhub` 内部（fetch/download/roles/adapters 的日志部分）、`db/`；**不改 `videosub/migrations/` 任何文件**；`main.py` 的 traceback、`SystemExit` 与 `_run_child` 出口统一；`util.py` 旧接口暂留给尚未迁移的调用点。跑现有单测与主管线入口的 `--help` / `--print-models`。
3. 迁移 CLI 与 modelhub 报表：`cli/` 各脚本、`videosub/modelhub/__main__.py`、`_args.py`；每行报表改成日志行，`--json` 分支不动；入口接 `run_cli`；按新流向更新既有测试（sync/db 优先，再 fetch/best/platform）。
4. 收尾：删除 `util.py` 的 `log` / `hr` / `_init_console`，全仓扫残留导入与 `print`；加 AST 守卫测试；确认 `videosub/migrations/` 的 diff 为空；更新文档与 AGENTS 规则；全量验证与冒烟。

- 每批完成停下汇报改动与验证结果，等明确指令再做下一批；计划确认不等于批准执行。开工前先按批列出要改的文件与验证命令。

## 详细验收标准

1. 格式与三级：本程序写出的 stdout 日志行匹配 `^\d{2}:\d{2}:\d{2} \[<阶段>\] .+$`（阶段在词表内）；stderr 只出现 `[警告]` / `[错误]` 日志行（`^\d{2}:\d{2}:\d{2} \[(警告|错误)\] .+$`）；两者都没有空行、`===` 横幅、旧 `[1/3]` / `⚠` / `✔` 装饰；时间取本地时间、每行取值、补零。
2. 流向：一次正常运行的普通信息全在 stdout，警告与错误全在 stderr；单独重定向 stdout 后仍是统一日志行；`2>&1` 合流时行序与操作顺序一致（每条 flush）。
3. 覆盖：主管线父进程与 `--child` 子进程共用同一格式；`cli/` 全部脚本与 `modelhub` 子命令都有统一输出；报表项（doctor、migrate --status/--check、check_engines、--print-models、--memory-report、modelhub list/verify/db/resolve/fetch）逐行统一；`modelhub list --json` 的 stdout 可被 `json.loads` 且不含日志前缀。**豁免**：argparse `--help`/用法错误（含 modelhub 无子命令的 help）、第三方原生库与 ffmpeg 原始输出、`--json` 机器输出；验收正则只套在本程序 logger 与 `run_cli` 的行上。
4. 级别语义：既有跳过、降级、兜底改为 `[警告]`（抽查：显存不足改 CPU、跳过非视频、单批失败兜底、模型表同步失败、未评分数提示、配额提示三行、`_log_stop` 的配额与锁停推行）；既有失败出口（未知引擎、缺模型、数据库启动检查失败、子进程失败、未捕获异常、`_log_stop` 的其它异常、`cli/sync.py` 的非 0 出口与失败汇总）为 `[错误]`；警告与错误行不带阶段标签；级别判定单测覆盖 4 条语义与同步样例。
5. 退出码不变：doctor 0/1、migrate --status 0/1（`--check` 未就绪 1）、modelhub resolve 未知模型 2、check_engines 失败 1、zhsub 无参数 1、子进程失败 2；传播到 `run_cli` 的 `KeyboardInterrupt` → 130；`_run_child` 捕获路径返回 130、父进程最终 2 不变；argparse 的 `--help` 与参数错误文本保持原样。
6. 工程验证：`python -m compileall -q cli videosub` 通过；`python -m unittest discover -s videosub/tests -v` 全部通过（含新的 `test_log.py`）；`git diff` 不触及 `modelhub/fingerprint.py`，也不触及 `videosub/migrations/`（所有历史迁移文件 SHA 不变），同一 cfg 下改动前后的 `clean_fingerprint` / `translate_fingerprint` 结果一致；`python cli/*.py --help` 逐个退出 0（`zhsub.py --help` 也 0）。
7. 守卫：AST 扫描显示 `cli/`、`videosub/`（除 tests、`utils/log.py` 写入口、modelhub `--json` 的 print）没有直接 `print(`；全仓没有 `util.log` / `hr` 的引用；旧标签（`[错误]`、`[失败]`、`[跳过]`、`[同步]` 等）不再作为消息开头；文档与 AGENTS 规则里旧的「util.log / 两级缩进」描述已更新。
8. 实跑命令并贴输出：`python zhsub.py --print-models`、`python -m videosub.modelhub db list`、`python -m videosub.modelhub list --json`（校验可解析）、`python cli/doctor.py`、`python cli/migrate.py --status`、`python zhsub.py --memory-report`、`python cli/gen_env_example.py --check`；错误路径至少实跑一条（如 `python -m videosub.modelhub resolve __none__`）确认错误只在 stderr。如本机模型与显存可用，再跑一次短视频或带原语言字幕视频的最小主管线（含 `--child`），确认子进程输出同格式；不可用时在汇报里写明未做及原因。
9. 文档：`videosub/docs/usage.md` 的「命令行日志」与实现的格式、词表、级别、流向一致；不写修复过程或历史叙述。

## 风险与恢复方式

- 300 余处文案改写容易漏改或把级别判错 → 用 AST 守卫、单测与逐 CLI 输出正则兜底；按批跑测试与入口冒烟。
- 普通信息走 stdout、警告与错误走 stderr，管道缓冲可能造成交错错序 → 每条 flush、模块级锁串行写单行；验收用 `2>&1` 检查时间戳与操作顺序。
- 多行消息（traceback、配额提示三行）拆行后行数变多，脚本若按旧整段文本 grep 会失效 → 拆行保留原文、每行带同一标签；现有测试按第 5 节清单改成按行/消息正文断言，强度不降低。
- `log` 参数协议变化：`None` 在输出型函数（llm/fetch/download/adapters.fetch）是默认阶段 logger、在静默型函数（db 层、Store、models_db.sync、modelhub.apply）是保持静默 → 逐函数列清（第 4 节），入口与测试按契约传 Logger/None；`check_engines` 用 `silent()`；迁移 `up` 保持可调用协议，`Logger.__call__` 兼容旧 `log(...)`。
- 历史迁移不能改 → `videosub/migrations/` 全程不动，验收 `git diff` 为空与 SHA 不变；旧迁移文案由 `Logger.__call__` 去掉旧 `[迁移]` 前缀，保证单标签；若误改迁移文件会触发 SHA 校验启动失败，按 git 恢复原文件而不是改账本。
- 先全量迁移再删 `util.log` / `hr`，删除后跑 AST 守卫与 compileall；残余引用会在单测或入口冒烟里暴露。
- 本单不改数据库结构、缓存指纹文件或写盘内容；改动只在本地工作区、按批验证，不提交（除非另行确认）；出现回归按 `git diff` 逐文件回退，不触碰用户数据与缓存。

## 待确认事项

- 无阻塞。已确认的决定见「目标与依据」；计划本身待审阅，确认计划不等于批准执行。
- 范围标注：v0.2.0 里程碑 PLAN-1/PLAN-2 把 VZS-15 列为本版并依赖 VZS-14，但 VZS-15 的 TICKET「目标版本」目前仍为「未排期」，由 CLI 派生的里程碑工单清单当前只有 VZS-1、2、3、4、14、23 六张（VZS-5、6、15、22 未挂）。本计划不改目标版本，此范围归属留待用户或对应工单计划确认；VZS-15 的格式沿用本计划、不另设开关。
- 里程碑 PLAN-1 中 VZS-14/VZS-15「stderr 输出、级别过滤」「去掉 tqdm、print、ffmpeg 等服务端细节噪音」的旧描述与用户确认口径不符；本次已通过 `milestone.py plan` 在 v0.2.0 新建 PLAN-2 修订，旧 PLAN-1 保留不改。
- 报表中“证书/工具版本/模型路径”等环境相关的具体数值与措辞由实现按现有文案保留，仅压平成单行；若实跑发现某条本程序输出既非日志也非豁免（argparse/JSON/第三方原始输出），按漏迁移处理而不是加入豁免。
