# PLAN-1 统一命令行日志格式

- 制定时间：2026-12-26T18:44:14+08:00
- Git 基线：intergration/v0.2.0@13efc2（tree 6e0300）
- 工作区：未提交修改 3 项（HEAD tree 不包含）
- 替代计划：无

## 目标与依据

为 VideoZhSub 本机命令行建立一套统一、人类可读的日志输出，覆盖主管线（父进程与 `--child` 子进程）、`cli/` 下全部脚本与 `python -m videosub.modelhub` 各子命令。每条本程序自己的输出都是一行记录：`HH:MM:SS [标签] 消息`。只改输出的组织方式，不改业务判断、退出码、数据与缓存。

已与用户确认的口径：

- 普通信息：`18:35:51 [翻译] 消息`，方括号写阶段。
- 警告：`18:35:51 [警告] 消息`；错误：`18:35:51 [错误] 消息`。警告和错误不写阶段，直接用级别作标签。
- 只有普通信息、警告、错误三级；不设调试级，不新增 `--verbose` / `--quiet` 之类开关或环境变量；默认全部输出。
- 普通信息写 stdout（主管线、子进程、报表命令都在内）；警告和错误写 stderr。每条写后 flush，保证交错顺序。
- 报表命令（doctor、migrate --status/--check、check_engines、--print-models、--memory-report、modelhub list/verify/db/resolve 等）的表格与摘要也逐行改成统一日志行；`modelhub list --json` 的机器可读 JSON 保持原样写 stdout。
- 只统一本程序自己的输出：第三方库（crispasr/llama.cpp、torch、transformers、comet、NLLB 等）与 ffmpeg 的原始输出不定制格式、不改静默/捕获逻辑，它们造成的失败仍由本程序的错误行说明。argparse 的 `--help` 与参数错误文本属命令行接口文本，不改成日志行；测试输出、云端 Worker 日志、ticket/milestone 工具也不在范围内。
- 目标版本 v0.2.0：v0.2.0 的 PLAN-1 把 VZS-14 列为日志基础单，VZS-15 依赖它。

依据：工单 VZS-14「统一命令行日志格式」；v0.2.0 的 PLAN-1。现状约 35 个文件、300 余处 `print`/`log` 调用，没有共享日志模块；横幅（`hr()` 的 `===`）、空行、缩进与前缀（`[错误]`、`[失败]`、`[跳过]`、`[清洗]`、`⚠`、`✔`、`[1/3]`）混用，警告与普通信息无法从格式上区分。

## 详细方案

### 1. 新增共享模块 `videosub/utils/log.py`

- 阶段词表（固定）：`启动`、`视频`、`识别`、`清洗`、`翻译`、`打分`、`择优`、`字幕`、`烧字幕`、`报告`、`模型`、`下载`、`数据库`、`迁移`、`记忆`、`同步`、`体检`、`环境`、`清理`。`get_logger(stage)` 只接受词表内的阶段；扩展词表须同步文档。
- `Logger` 对象绑定一个阶段，提供 `info(msg)`、`warn(msg)`、`error(msg)`；`__call__(msg)` 等同 `info`，兼容现有按回调传递的 `log` 参数。`silent()` 返回丢弃全部输出的 logger，供 `check_engines` 等需要压掉模型加载日志的调用方使用。
- 行格式与时间：
  - `info` → `HH:MM:SS [阶段] 消息`，写 `sys.stdout`；`warn` → `HH:MM:SS [警告] 消息`，写 `sys.stderr`；`error` → `HH:MM:SS [错误] 消息`，写 `sys.stderr`。
  - 时间取该行写出时的本地时间，24 小时制、时/分/秒补零；一行只取一次。不输出日期与毫秒。
- 消息归一化：
  - 去掉首尾空白；空消息不输出。
  - 消息含换行时按行拆成多条同标签的记录（traceback、ffmpeg 错误尾部的原文逐行带同一标签），保证一条记录只有开头一个时间加一个标签；原文内容不改写。
  - 旧文案里的 `[错误]`、`[失败]`、`[跳过]`、`⚠`、`✔`、`[清洗]`、`[翻译]`、`[模型表]` 等标签或符号不再留在消息里，由 logger 的阶段或级别承担；引擎名、角色名、文件名、百分比等对象名留在消息中。旧的 `[1/3]` 步骤编号改成 `1/3` 之类正文写法。
  - 去掉消息内部靠前导空格做的“两级缩进”；需要表达层级时用文字（例如“跳过：清洗模型未变”），不再靠缩进。
- 写入口：
  - 三级共用同一写入口；输出流在调用时取当前 `sys.stdout` / `sys.stderr`（重定向与测试替换可用）；每条写后 flush。
  - 保留现有 `UnicodeEncodeError` 降级替换（GBK 控制台不因符号崩掉）。
  - 提供纯函数 `format_line(level, stage, message, when)` 供单测；`when` 由调用方传入固定时间。
- `run_cli(main)` 顶层边界：
  - 所有入口的 `if __name__ == "__main__"` 改成 `raise SystemExit(run_cli(main))`（`cli/*.py`、`videosub/modelhub/__main__.py`）。
  - 业务代码里的 `raise SystemExit("…")` 字符串消息 → 去掉旧前缀后以 `[错误]` 逐行写 stderr，退出码沿用（字符串按 1）。
  - 整数 `SystemExit`（含 argparse 的 2）原样退出，不重复打印；正常返回值原样返回。
  - `KeyboardInterrupt` → `[警告] 已中断`，退出 130（`_run_child` 的 130 保持）。
  - 其它未捕获异常 → `[错误] <异常摘要>` 加 traceback 逐行（都带 `[错误]` 前缀），退出 1。
- `videosub/utils/util.py`：删除 `log()`、`hr()` 与无人调用的 `_init_console()`；进度、表格渲染等保留。同步改掉 `videosub/utils/AGENTS.md`、`services/AGENTS.md`、`db/AGENTS.md`、`pipelines/AGENTS.md` 中「用 util.log」「日志带阶段前缀和两级缩进」的表述，统一指向 `utils/log.py` 的 `get_logger`。
- `hr()` 的横幅与空行取消，改成普通阶段行（例：`18:35:51 [视频] ■ name.mp4`、`18:35:51 [报告] 完成: 成功 2 个 / 失败 0 个, 总用时 3:12`）。

### 2. 级别判定标准与样例

- 普通信息：正常流程、进度与结果、报表里通过或正常的行。例：`18:35:51 [翻译] 翻译 30.0% (12/40 句)`、`18:35:51 [识别] 识别完成: 42 段（对齐前）…`、`18:35:51 [字幕] 字幕: out.zh.srt（已用新结果覆盖旧字幕）`。
- 警告：可继续、但需注意的降级、跳过、回退或失败兜底。例：`18:35:51 [警告] Hy-MT 显存不够，改用 CPU`、`18:35:51 [警告] 跳过：不是视频文件 a.txt`、`18:35:51 [警告] 模型文件不存在，跳过：GalTransl…`、`18:35:51 [警告] 打分失败，本轮保留待补分译文`、`18:35:51 [警告] 本机模型表同步失败，继续使用已有记录：…`。
- 错误：让当前命令或当前视频失败的事项，以及最终失败结论。例：`18:35:51 [错误] 不认识的引擎: bogus`、`18:35:51 [错误] 数据库启动检查失败：…`、`18:35:51 [错误] 所有翻译引擎都不可用`、`18:35:51 [错误] name: ffprobe 打不开该文件…`、`18:35:51 [错误] 有需要处理的项目：ffmpeg`。
- 报表：通过/正常的行是普通信息（带阶段）；列出的问题项是警告（doctor 的缺失项、verify 的配置问题/缺失/孤儿文件等）；让退出码非 0 的总结是错误。`check_engines` 每个模型的失败行是错误。
- 逐处按语义判定，不按旧前缀机械映射；`warn` / `error` 不带阶段参数。

### 3. 各入口与模块的落点

| 位置 | 阶段 | 改法 |
|---|---|---|
| `pipelines/main.py` | `启动` / `视频` / `报告` / `数据库` / `模型` | 启动摘要、模型与队列信息、子进程拉起改 `[启动]`；每个视频的标题、跳过改 `[视频]`；完成汇总改 `[报告]`；`db_file.prepare`、`modelhub.require_roles`、`model_db.sync` 的失败走对应级别；`traceback.print_exc()` 交给 logger 逐行输出；`_run_child` 的非 0 返回与 `KeyboardInterrupt` 按级别 |
| `pipelines/steps.py` 及 `asr.py`、`clean.py`、`translate.py`、`scoring.py`、`best.py`、`report.py`、`fast.py`、`standard.py`、`resident.py`、`sync_remote.py` | 各自阶段 | 模块级 `get_logger(阶段)`；`steps.py` 按所在步骤取 `[识别]` / `[清洗]` / `[翻译]` / `[择优]` / `[字幕]` / `[视频]`；保留现有 10% 节流进度，改成普通 `info` 行，不新增原地刷新进度条；`hr` 调用换成 `[视频]` / `[报告]` 行 |
| `services/llm.py` | 调用方决定 | `LocalLLM` 的 `log` 改为 Logger（未传时默认 `[模型]`）；`translate.py` 传 `[翻译]`、`clean.py` 传 `[清洗]`；消息里的 `[label]` 括号并入正文（如 `Hy-MT: 就绪…`）；显存不足改 CPU、会话重开、单批失败用警告，进度与就绪用信息 |
| `services/media.py`、`subtitles.py`、`memory.py`、`models_db.py`、`work_lock.py` | `烧字幕` / `字幕` / `记忆` / `同步` / `模型` / `清理` | 改用对应阶段 logger；渲染与烧字幕进度仍为普通信息；`SystemExit` 消息去掉旧 `[错误]` 前缀（由入口加级别） |
| `adapters/nllb-200-3-3b.py`、`adapters/cometkiwi-wmt22.py`、`adapters/roles.py` 及 `modelhub/adapters/*` 的日志部分 | `翻译` / `打分` / `下载` | 加载、进度、打分、下载计划改成 logger 行；已有静默捕获（`_silent_io`、fd 捕获）不动 |
| `db/sqlite.py`、`db/migrate.py`、`migrations/` 里带 `log` 的脚本 | `数据库` / `迁移` | 注入参数 `log` 默认改 `None`，内部取默认阶段 logger；`cli/migrate.py` 传入 `[迁移]`；`up(conn, log)` 改调 `log.info`；摘要与失败行按级别 |
| `modelhub/fetch.py`、`download.py`、`__init__.py`、`catalog.py`、`resolve.py`、`adapters/base.py` | `下载` / `模型` | 默认值 `log=print` 改成 `None`（取阶段 logger）；下载计划与进度为信息，失败为错误；`catalog` / `resolve` / `require_roles` 的 `SystemExit` 去掉旧前缀 |
| `cli/doctor.py`、`cli/check_engines.py` | `体检` | 表格压平成日志行（每项一行，保留 OK/缺失、名称与关键数值）；section 标题改普通行；`check_engines` 的 `log=lambda *_: None` 改 `silent()`；问题项为警告、模型体检失败行为错误、总结失败为错误；退出码不变 |
| `cli/migrate.py` | `迁移` | `--status` / `--check` 每行一个迁移状态改成日志行；执行路径的迁移输出与汇总统一；失败改 `[错误]`；退出码不变 |
| `cli/fetch_models.py`、`gen_env_example.py`、`sync.py` | `下载` / `环境` / `同步` | 全部行改成统一格式（`[ok]`、`[写入]`、`[不一致]`、`[同步]` 等字样并入正文或去掉），错误走 `error`；退出码不变 |
| `videosub/modelhub/__main__.py` | `模型` / `下载` | `list`、`verify`、`db list/missing/fast`、`resolve`、`fetch` 改成日志行；`--json` 分支继续 `print(json.dumps(...))` 原样写 stdout；字段保留，列对齐改为行内文字（如 `hy_mt role=translate 状态=OK …`） |
| `cli/_args.py`、`cli/zhsub.py` 及各入口的 `__main__` | — | `_args` 的 `SystemExit` 文本去掉前缀；入口包 `run_cli`；argparse 帮助与用法保持原样 |

补充约束：

- 子进程 `--child` 与父进程走同一套模块与入口，不另设日志格式；子进程的 stdout/stderr 仍被父进程继承。
- 任务推进保持“每条一行、写完即刷”。循环里的进度按原节流频率输出，每条一个时间；不引入 `\r` 覆盖行、进度条库或后台线程。
- 业务错误原本通过 `SystemExit` 文本上抛的，继续上抛，由上层或 `run_cli` 统一变成错误行；已经 `return` 非 0 的路径不改成抛异常，退出码全部保持原值。
- `SystemExit` 消息、`log` 文案中的旧 `[错误]` / `[失败]` 前缀逐个去掉，不留双重标签。

### 4. 文档与测试

- `videosub/docs/usage.md` 新增「命令行日志」一节：三级样例、stdout/stderr 去向、阶段词表、报表与 `--json` 例外、第三方与 argparse 边界。核对文档里引用的日志原文（`usage.md`、`troubleshooting.md`、`models.md`、`memory.md` 等），随新格式更新。
- 新增 `videosub/tests/test_log.py`：
  - `format_line` 三级黄金样例（固定时间）：`18:35:51 [翻译] …`、`18:35:51 [警告] …`、`18:35:51 [错误] …`；不含日期/毫秒；时间补零。
  - 流向：info 只到 stdout，warn/error 只到 stderr；重定向流后仍生效；写后 flush。
  - 消息归一化：多行拆成同标签多行、空消息丢弃、首尾空白去掉、旧 `[错误]` 前缀不再出现。
  - 词表：未知阶段抛 `ValueError`；`silent()` 不输出；`__call__` 等同 `info`。
  - `run_cli`：字符串 `SystemExit` → 错误行 + 退出码 1；整数 `SystemExit(2)` → 无额外输出；未捕获异常 → 错误行 + 逐行带标签的 traceback + 1；`KeyboardInterrupt` → 警告行 + 130；正常返回值原样。
  - 代表性报表：`modelhub list --json` 的 stdout 仍可 `json.loads` 且无日志前缀；`modelhub list` / `verify`、`doctor`、`migrate --status`、`zhsub --print-models` 的 stdout 每行匹配 `^\d{2}:\d{2}:\d{2} \[[^]]+\] .+$`，错误只出现在 stderr（mock 固定环境数据）。
  - 约定守卫：用 AST 扫 `cli/` 与 `videosub/`（排除 tests、`utils/log.py` 的写入口与 `modelhub/__main__.py` 的 `--json` 输出）不得直接调用 `print(`；不得再出现对已删 `util.log` / `hr` 的引用。
- 现有测试里有 5 个文件出现 stdout/stderr 的捕获或替换（`test_sync.py`、`test_db.py`、`test_sync_isolation.py`、`test_best.py`、`test_fetch.py`，约 55 处匹配）。其中不少断言把错误信息当作 stdout 捕获；迁移后按新流向同时捕获两条流或改捕获 stderr，断言内容与强度不降低（`test_db.py:1532` 的旧 `[错误]` 前缀断言随新格式更新）。

## 实施步骤

1. 基础：新增 `videosub/utils/log.py`（格式、三级、阶段词表、`run_cli`、`silent`、`format_line`）与 `videosub/tests/test_log.py`；不动调用点。跑新单测。
2. 迁移主管线（最大一批）：`pipelines/`、`services/`、`modelhub` 内部（fetch/download/roles/adapters 的日志部分）、`db/` 与 `migrations/`；`main.py` 的 traceback 与 `SystemExit` 出口统一；`util.py` 旧接口暂留给尚未迁移的调用点。跑现有单测与主管线入口的 `--help` / `--print-models`。
3. 迁移 CLI 与 modelhub 报表：`cli/` 各脚本、`videosub/modelhub/__main__.py`、`_args.py`；每行报表改成日志行，`--json` 分支不动；入口接 `run_cli`；按新流向更新既有测试的捕获。
4. 收尾：删除 `util.py` 的 `log` / `hr` / `_init_console`，全仓扫残留导入与 `print`；加 AST 守卫测试；更新文档与 AGENTS 规则；全量验证与冒烟。
- 每批完成停下汇报改动与验证结果，等明确指令再做下一批；计划确认不等于批准执行。开工前先按批列出要改的文件与验证命令。

## 详细验收标准

1. 格式与三级：stdout 每行匹配 `^\d{2}:\d{2}:\d{2} \[<阶段>\] .+$`（阶段在词表内）；stderr 只出现 `[警告]` / `[错误]` 开头的日志行；两者都没有空行、`===` 横幅、旧 `[1/3]` / `⚠` / `✔` 装饰；时间取本地时间、每次调用取值。
2. 流向：一次正常运行的普通信息全在 stdout，警告与错误全在 stderr；单独捕获 stdout 重定向后仍是统一日志行；`2>&1` 合流时行序与操作顺序一致（每条 flush）。
3. 覆盖：主管线父进程与 `--child` 子进程共用同一格式；`cli/` 全部脚本与 `modelhub` 子命令都有统一输出；报表项（doctor、migrate --status/--check、check_engines、--print-models、--memory-report、modelhub list/verify/db/resolve）逐行统一；`modelhub list --json` 的 stdout 可被 `json.loads` 且不含日志前缀。
4. 级别语义：既有跳过、降级、兜底改为 `[警告]`（抽查：显存不足改 CPU、跳过非视频、单批失败兜底、模型表同步失败）；既有失败出口（未知引擎、缺模型、数据库启动检查失败、子进程失败、未捕获异常）为 `[错误]`；警告与错误行不带阶段标签。
5. 退出码不变：doctor 0/1、migrate --status 0/1（`--check` 未就绪 1）、modelhub resolve 未知模型 2、check_engines 失败 1、zhsub 无参数 1、子进程失败 2 等路径改造前后一致；argparse 的 `--help` 与参数错误文本保持原样。
6. 工程验证：`python -m compileall -q cli videosub` 通过；`python -m unittest discover -s videosub/tests -v` 全部通过（含新的 `test_log.py`）；`git diff` 不触及 `modelhub/fingerprint.py`，同一 cfg 下改动前后的 `clean_fingerprint` / `translate_fingerprint` 结果一致；`python cli/*.py --help` 逐个退出 0。
7. 守卫：AST 扫描显示 `cli/`、`videosub/`（除 tests、`utils/log.py` 写入口、modelhub `--json` 的 print）没有直接 `print(`；全仓没有 `util.log` / `hr` 的引用；文档与 AGENTS 规则里旧的「util.log / 两级缩进」描述已更新。
8. 实跑命令并贴输出：`python zhsub.py --print-models`、`python -m videosub.modelhub db list`、`python -m videosub.modelhub list --json`（校验可解析）、`python cli/doctor.py`、`python cli/migrate.py --status`、`python zhsub.py --memory-report`、`python cli/gen_env_example.py --check`；错误路径至少实跑一条（如 `python -m videosub.modelhub resolve __none__`）确认错误只在 stderr。如本机模型与显存可用，再跑一次短视频或带原语言字幕视频的最小主管线（含 `--child`），确认子进程输出同格式；不可用时在汇报里写明未做及原因。
9. 文档：`videosub/docs/usage.md` 的「命令行日志」与实现的格式、词表、级别、流向一致；不写修复过程或历史叙述。

## 风险与恢复方式

- 300 余处文案改写容易漏改或把级别判错 → 用 AST 守卫、单测与逐 CLI 输出正则兜底；按批跑测试与入口冒烟。
- 普通信息走 stdout、警告与错误走 stderr，管道缓冲可能造成交错错序 → 每条 flush；验收用 `2>&1` 检查时间戳与操作顺序。
- 多行消息（traceback、ffmpeg stderr 尾部）拆行后行数变多，脚本若按旧整段文本 grep 会失效 → 拆行保留原文、每行带同一标签；现有 5 个测试文件的流捕获按新流向更新，断言强度不降低。
- 注入的 `log` 参数从 `print` / 匿名函数改为 Logger（`check_engines` 的 `log=lambda *_: None`、各处的 `log=print` 默认值）→ 统一默认 `None` 并在内部取阶段 logger；体检用 `silent()`；迁移 `up(conn, log)` 由执行器归一。
- 先全量迁移再删 `util.log` / `hr`，删除后跑 AST 守卫与 compileall；残余引用会在单测或入口冒烟里暴露。
- 本单不改数据库结构、缓存指纹文件或写盘内容；改动只在本地工作区、按批验证，不提交（除非另行确认）；出现回归按 `git diff` 逐文件回退，不触碰用户数据与缓存。

## 待确认事项

无。已确认的决定见「目标与依据」；计划本身待审阅，确认计划不等于批准执行。
