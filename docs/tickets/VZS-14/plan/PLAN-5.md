# PLAN-5 统一命令行日志格式（第五轮修订，替代 PLAN-4）

- 制定时间：2026-12-26T19:48:31+08:00
- Git 基线：intergration/v0.2.0@13efc2（tree 6e0300）
- 工作区：未提交修改 6 项（HEAD tree 不包含）
- 替代计划：[PLAN-4](PLAN-4.md)

## 目标与依据

为 VideoZhSub 本机命令行建立一套统一、人类可读的日志输出，覆盖主管线（父进程与 `--child` 子进程）、`cli/` 下全部脚本（`zhsub`、`doctor`、`migrate`、`check_engines`、`fetch_models`、`gen_env_example`、`sync`）与 `python -m videosub.modelhub` 各子命令（`list`、`verify`、`db list/missing/fast/sync`、`resolve`、`fetch`）。每条本程序自己的输出都是一行记录：`HH:MM:SS [标签] 消息`。只改输出的组织方式，不改业务判断、退出码、数据与缓存。

已与用户确认的口径：

- 普通信息：`18:35:51 [翻译] 消息`，方括号写阶段。
- 警告：`18:35:51 [警告] 消息`；错误：`18:35:51 [错误] 消息`。警告和错误不写阶段，直接用级别作标签。
- 只有普通信息、警告、错误三级；不设调试级，不新增 `--verbose` / `--quiet` 之类开关或环境变量；默认全部输出。
- 普通信息写 stdout（主管线、子进程、报表命令都在内）；警告和错误写 stderr。每条写后 flush，保证交错顺序。
- 报表命令（doctor、migrate --status/--check、check_engines、--print-models、--memory-report、modelhub list/verify/db/resolve/fetch 等）的表格与摘要也逐行改成统一日志行；`modelhub list --json` 的机器可读 JSON 保持原样写 stdout。
- 只统一本程序自己的输出：第三方库（crispasr/llama.cpp、torch、transformers、comet、NLLB 等）与 ffmpeg 的原始输出不定制格式、不改静默/捕获逻辑，它们造成的失败仍由本程序的错误行说明。argparse 的 `--help` 与参数错误文本属命令行接口文本，不改成日志行；测试输出、云端 Worker 日志、ticket/milestone 工具也不在范围内。
- 目标版本 v0.2.0：v0.2.0 里程碑 PLAN-3 当前已入版的 6 张包含 VZS-14（日志基础单）；VZS-15 是待确认候选（目标版本仍为「未排期」），若日后确认纳入则沿用本格式与 helper。

依据：工单 VZS-14「统一命令行日志格式」；v0.2.0 里程碑 PLAN-3。现状约 36 个文件、280 余处 `print`/`log` 类调用（粗计：`print(` 78 处，`log(` 与日志方法约 207 处），没有共享日志模块；横幅（`hr()` 的 `===`）、空行、缩进与前缀（`[错误]`、`[失败]`、`[跳过]`、`[清洗]`、`⚠`、`✔`、`[1/3]`）混用，警告与普通信息无法从格式上区分。

本次 PLAN-5 相对 PLAN-4 的修订（修复第 4 轮评审 N1～N3，均已由独立复核确认；PLAN-4 及更早的修订保留如下）：

- 跳过级别口径（N1）：「跳过一律警告」限定为可继续的非终态跳过；命令前置条件失败、以非 0 退出的含「跳过」文案仍是 `[错误]`，明确 `cli/sync.py:60-62` 的 `未配置 ZHSUB_SYNC_URL / ZHSUB_SYNC_TOKEN，跳过同步`（返回 2）与 `:66-68` 的 `记忆库没打开，跳过`（返回 1）为 `[错误]` stderr（与下方同步规则一致）。
- 验收命令（N2）：工程验证的 `--help` 检查改为显式循环七个入口（`zhsub doctor migrate check_engines fetch_models gen_env_example sync`），逐个运行 `python "cli/<入口>.py" --help` 并检查退出码 0；不再使用会把 `cli/_args.py`、`cli/*.args.py` 一并展开的通配符写法。
- 源码事实（N3）：`services/subtitles.py` 没有 `SystemExit`，删除该「`SystemExit` 去旧前缀」要求；保留 `:183` 提示改 warn 等日志要求。

本次 PLAN-4 相对 PLAN-3 的修订（修复第 3 轮评审 F3-1～F3-4 与复核补充 A3-1、A3-2；PLAN-3 相对 PLAN-2 的修订保留如下）：

- 既有测试清单校正：Doctor 探针失败用例（`test_db.py:1434-1446`）双流捕获，在 stderr 断言 `[警告]` 行含 `probe failed`，保留返回值与上下文退出断言；`CheckEnginesCli._run` 拆开 stdout/stderr 返回，全通过用例 `:1492` 的负断言改为两流均不含失败正文，`:1502` 失败正文在 stderr，`:1508` 已禁用提示保持 `[错误]` 在 stderr，`:1523` 跳过行 `[警告]` 在 stderr、随后 `没有可体检的 GGUF 翻译模型。` 的 `[错误]` 在 stderr；`test_sync.py:1346-1378` 整个跨午夜方法列入必改并写明双流计数。
- 逐文件落点补 `videosub/modelhub/params.py:16`：删除无用 `from ..utils.util import log`，不保留模块级 `log`；守卫改为检查 `ImportFrom` 等导入形式。
- 口径澄清：可继续的非终态跳过为警告（包括报表跳过行），由此退出码非 0 的总结是错误；命令前置条件失败而非 0 退出的含「跳过」文案（如 `cli/sync.py:60-62`、`:66-68`）仍为错误（见第 2 节）。

本次 PLAN-3 相对 PLAN-2 的修订：

- 逐文件写明唯一阶段落点（见第 3 节）：补齐 `scoring.py`（同步内补分 → `同步`，`--fix-scores` → `打分`）、`media.py`、`subtitles.py`、`memory.py`、`models_db.py`、`work_lock.py`；纠正 adapters 路径为 `videosub/modelhub/adapters/…`；明确 `db/sqlite.py` 与 `db/migrate.py` 共用调用方传入的同一个 Logger，`models_db.sync` 固定由调用方传 `模型`；`media.py:239` 回显的 ffmpeg 原始尾段保持原文、不加日志前缀。
- 重写「既有测试修订清单」，补齐旧清单漏项并订正行段：`test_db.py:1265-1269`、`:1349-1353`，`test_sync.py:1110-1238`、`:1972-2011`、`:855-857`，`test_sync_isolation.py:78-95`、`:649-811` 及公共 helper `:268`；移除不属日志迁移的 `test_platform.py`，`test_best.py:466` 降为可选；写明模块级 `log` 兼容属性的约定与 `test_sync.py:856` 的断言改法。
- 明确 `_render_table` 保持纯函数，由 `report.py` 调用点逐行 info；`modelhub list --json` 时未知模型提示改为 `[警告]` 写 stderr，stdout 仍只有可解析的 JSON。
- 修正同步退出码表述：配额/锁在管线内部只令本轮停手（警告），`cli/sync` 因 `push_failed` 或锁异常仍返回 1，其失败结论/带后缀汇总为错误。
- LLM 等注入签名只改 `log` 的默认值，保留全部现有参数（本文用 `…` 表示未列出的既有参数）。
- 里程碑范围口径：v0.2.0 当前已入版 6 张（VZS-1、2、3、4、14、23），VZS-5、6、15、22 为待确认候选，不计入本版验收、依赖与发布条件（见「待确认事项」）。

## 详细方案

### 1. 新增共享模块 `videosub/utils/log.py`

- 阶段词表（固定 19 个）：`启动`、`视频`、`识别`、`清洗`、`翻译`、`打分`、`择优`、`字幕`、`烧字幕`、`报告`、`模型`、`下载`、`数据库`、`迁移`、`记忆`、`同步`、`体检`、`环境`、`清理`。`get_logger(stage)` 只接受词表内的阶段（不存在抛 `ValueError`）；扩展词表须同步更新文档。
- `Logger` 绑定一个阶段，提供 `info(msg)`、`warn(msg)`、`error(msg)`；`__call__(msg)` 等同 `info`，用于兼容迁移脚本按回调调用 `log(...)`；`silent()` 返回丢弃全部输出的 Logger。`Logger` 只接受 str 消息（非 str 转 `str`）。
- 行格式：
  - `info` → `HH:MM:SS [<阶段>] <消息>`，写 `sys.stdout`；`warn` → `HH:MM:SS [警告] <消息>`，写 `sys.stderr`；`error` → `HH:MM:SS [错误] <消息>`，写 `sys.stderr`。
  - 时间取该行写出时的本地时间，24 小时制、时/分/秒补零；一行只取一次；不输出日期与毫秒。
- 消息归一化：
  - 整条消息 `str(message).strip()` 后为空则不输出。
  - 消息含换行时逐行拆成多条同级别记录（traceback、配额提示三行等）：每行去掉行尾空白、跳过空行、各取当前时间；行内原文内容不改写（traceback 的代码缩进保留）。保证一条记录只有一个时间加一个标签。
  - 新代码调用点负责去掉旧文案里的 `[错误]`、`[失败]`、`[跳过]`、`[清洗]`、`[翻译]`、`[模型表]`、`[模型]`、`[复译]`、`[同步]`、`[NLLB]`、`[CometKiwi]`、`[提示]`、`[warn]`、`[ok]`、`[FAIL]`、`[快速模式]`、`[择优]` 等标签或 `⚠`/`✔` 符号，改由 logger 的阶段或级别承担；引擎名、角色名、文件名、百分比等对象名留在消息正文（如 `Hy-MT 就绪` 不再带方括号标签）；旧的 `[1/3]` 步骤编号改成正文 `1/3` 写法；去掉内部靠前导空格的两级缩进，层级改用文字表达（例如“跳过：清洗模型未变”）。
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
- `videosub/utils/util.py`：删除 `log()`、`hr()` 与无人调用的 `_init_console()`；`_render_table()` 保持纯函数并继续返回 `list[str]`，输出由 `report.py` 的调用点逐行 `info`；进度、表格渲染等工具保留。同步改 `videosub/utils/AGENTS.md`、`videosub/services/AGENTS.md`、`videosub/db/AGENTS.md`、`videosub/pipelines/AGENTS.md` 中「用 util.log」「日志带阶段前缀和两级缩进」的表述，统一指向 `utils/log.py` 的 `get_logger`。`videosub/utils/text.py`（zhconv 降级）与 `util.py:93` 的遗留 `util.log` 改 `get_logger("环境")` 的警告。
- `hr()` 的横幅与空行取消，改成普通阶段行：`steps.py:97` 的 `■ <文件名>` → `[视频] <文件名>`；`main.py:407` 的 `[1/3] <目录>` → `[视频] 1/3 <目录>`；`main.py:441` 的完成统计 → `[报告] 完成: 成功 2 个 / 失败 0 个, 总用时 3:12`；`report.py:16` 的 `报告 <文件名>` → `[报告] 报告 <文件名>`（原文内容保留，去掉 `===` 装饰与空行）。

### 2. 级别判定标准与样例

- 普通信息：正常流程、进度与结果、报表里通过或正常的行。例：`18:35:51 [翻译] 翻译 30.0% (12/40 句)`、`18:35:51 [识别] 识别完成: 42 段（对齐前）…`、`18:35:51 [字幕] 字幕: out.zh.srt（已用新结果覆盖旧字幕）`、`18:35:51 [报告] 完成: 成功 2 个 / 失败 0 个, 总用时 3:12`。
- 警告：可继续、但需注意的降级、跳过、回退或失败兜底。例：`18:35:51 [警告] Hy-MT 显存不够，改用 CPU`、`18:35:51 [警告] 跳过：不是视频文件 a.txt`、`18:35:51 [警告] 模型文件不存在，跳过：GalTransl…`、`18:35:51 [警告] 打分失败，本轮保留待补分译文`、`18:35:51 [警告] 本机模型表同步失败，继续使用已有记录：…`、`18:35:51 [警告] 还有 3 条没分数，跑一次 --fix-scores 补上`、`18:35:51 [警告] {encoder} 失败，改用 {fallback} 重试…`。
- 可继续的非终态跳过为警告（包括报表里的跳过行），例如 `check_engines` 的 `跳过不支持的翻译模型: nllb` → `[警告]` 写 stderr；跳过导致退出码非 0 时，随后的失败总结（例如 `没有可体检的 GGUF 翻译模型。`）为 `[错误]` 写 stderr。只是进度或说明的报表行仍是普通信息。命令前置条件失败、以非 0 退出的含「跳过」文案仍是错误：`cli/sync.py:60-62` 的 `未配置 ZHSUB_SYNC_URL / ZHSUB_SYNC_TOKEN，跳过同步`（返回 2）与 `:66-68` 的 `记忆库没打开，跳过`（返回 1）为 `[错误]` stderr（与下方「同步」规则及第 3 节 `cli/sync.py` 行一致）。
- 错误：让当前命令或当前视频失败的事项，以及最终失败结论。例：`18:35:51 [错误] 不认识的引擎: bogus`、`18:35:51 [错误] 数据库启动检查失败：…`、`18:35:51 [错误] 所有翻译引擎都不可用`、`18:35:51 [错误] name: ffprobe 打不开该文件…`、`18:35:51 [错误] 有需要处理的项目：ffmpeg`、`18:35:51 [错误] name: 失败…`。
- 报表：通过/正常的行是普通信息（带阶段）；列出的问题项是警告（doctor 的缺失项、verify 的配置问题/缺失/孤儿文件等）；`check_engines` 每个模型的失败行是错误；让退出码非 0 的总结是错误。全通过总结 `[体检] 体检通过: …` 为信息。
- 同步（`videosub/pipelines/sync_remote.py`、`cli/sync.py`）：
  - `quota_notice()` 仍是返回三行纯文本的函数（内容与现有测试断言一致，不带时间戳）；`quota_notice_once()` 通过 `warn(quota_notice())` 输出：三行各是一条 `[警告]` 行写 stderr、各取当前时间、同进程最多一次；`quota_notice_once` 仍受 `_NOTICE_LOCK` 保护（线程安全测试改为对 stderr 捕获或对 `sync_remote.log.warn` 打桩）。
  - `_log_stop`：`QuotaExceededError` → `warn`：`{what}：{exc}；本轮不再推送`；`_SyncLockError` → `warn`：`{what}未完成，同步锁不可用（{exc}）；{after}`；其它异常 → `error`：`{what}失败，本轮不再推送：{type}: {exc}`。
  - 配额/锁在管线内部只令本轮停手（`_log_stop` 记警告）。`cli/sync.py` 仍以 1 退出：配额耗尽还会置 `mem.push_failed=True`，`failed = bool(mem.push_failed)` 为真时，带失败后缀的成功汇总行记 `error`（`推送 line X 行、tr Y 行；收尾 best 拉取 Z 行（D1 配额用尽，见上方提示）` / `（部分失败，本地待推编号保留为空）`）；锁异常在 `cli/sync.py` 捕获，记 `error`：`手动同步未执行：{type}: {exc}` 并返回 1。`sync_remote` 里其余 `[同步]` 行（拒绝、冲突提示等）为 `info`；`_log_stop` 的配额/锁警告行保持警告级别，不因最终返回 1 改成错误。
  - `cli/sync.py`：`不认识的翻译模型: {raw}`（返回 2）、`未配置 ZHSUB_SYNC_URL / ZHSUB_SYNC_TOKEN，跳过同步`（返回 2）、`记忆库没打开，跳过`（返回 1）、`启动同步失败；本次不推送…`（返回 1）、`手动同步未执行：…`（返回 1）全部 `error`；成功且未失败的汇总 `推送 line X 行、tr Y 行；收尾 best 拉取 Z 行` → `[同步]` 信息（stdout）；`failed=True` 的带后缀汇总 → `error`（stderr，命令以 1 退出）。
  - `quota_notice_once` 的兜底输出不因失败汇总变级别：它始终是 `[警告]` 三行。
- 逐处按语义判定，不按旧前缀机械映射；`warn` / `error` 不接收阶段参数（阶段不显示，但 Logger 仍绑定确定阶段）。

### 3. 各入口与模块的落点

| 位置 | 阶段 | 改法 |
|---|---|---|
| `pipelines/main.py` | 按段：模块级 `log` = `启动`；`视频`、`报告`、`记忆`、`清理`、`模型`、`数据库` | 模块级 `log = get_logger("启动")` 保留同名属性；各分支见下方逐段说明。`hr` 改 `[视频]` / `[报告]` 行；`traceback.print_exc()` 改 `error(traceback.format_exc())` 逐行输出；进程内分支 `except SystemExit as exc: log(str(exc))` 改 `error(str(exc))`；db 启动检查失败两行、`require_roles` 失败 → error；`model_db.sync()` 失败 → 模型 warn；`_run_child` 的启动行/中断/异常按级别（中断 → 警告、return 130） |
| `pipelines/steps.py` | `prepare`→`视频`；`load_segments`→`识别`；`clean`→`清洗`；`translate`→`翻译`，其中择优两行→`择优`；`write_outputs` 写字幕→`字幕`、烧字幕→`烧字幕` | 各函数内取对应阶段 logger；保留现有 10% 节流进度（单行 info，不引入进度条）；`hr` 调换成 `[视频] <文件名>`；`load_segments` 内临时音频清理的 info/warn 也用 `识别`（warn 不显示阶段） |
| `pipelines/asr.py`、`clean.py`、`translate.py` | `识别` / `清洗` / `翻译` | 模块级 `log = get_logger(阶段)`；单阶段，所有调用继续走模块级 `log`。`translate.py` 调 `llm.get_llm(..., log=get_logger("翻译"))`，`clean.py` 传 `get_logger("清洗")` |
| `pipelines/fast.py`、`standard.py`、`resident.py` | `翻译` | `[快速模式]` 等并入正文；warning 用 `log.warn` |
| `pipelines/scoring.py` | `同步`（`rescore_rejected`）/ `打分`（`fix_scores`） | 模块级 `log = get_logger("打分")`（`fix_scores` 及其调用点走 `log`）；`rescore_rejected` 内使用 `get_logger("同步")`（同步流程内的补分/失败提示归 `同步`；warn/error 级别）；`--fix-scores` 的缺分/补分完成/统计等归 `打分` |
| `pipelines/best.py` | `记忆` | 所有日志固定 `get_logger("记忆")`（失败 warn、信息 info） |
| `pipelines/report.py` | `报告` | 模块级 `log = get_logger("报告")`；`hr` 改信息行，`log("")` 空行删除；`_render_table(...)` 保持只返回行列表的纯函数，`print_report` 在调用点把非空行去掉前导缩进后逐行 `log(...)`（不再要求 utils 里改） |
| `pipelines/sync_remote.py` | `同步` | 模块级 `log = get_logger("同步")`，全部调用走它；按第 2 节同步规则定级别 |
| `services/llm.py` | 调用方注入：`翻译` / `清洗`；`None` 默认 `模型` | `LocalLLM.__init__(cfg, log=None, …)`、`get_llm(cfg, log=None, …)`（未列出的既有参数 `path`、`role`、`gpu_layers`、`label`、`protocol` 等全部保留，只改 `log` 默认值 `print` → `None`）；`None` → `get_logger("模型")`；`translate.py` 传翻译、`clean.py` 传清洗、`check_engines` 传 `silent()`；显存不足改 CPU、会话重开、单批失败用警告，进度与就绪用信息 |
| `services/media.py` | `烧字幕` | `run_with_progress` 的进度行用 `get_logger("烧字幕")` info；`burn` 的 `encoder 失败，改用 fallback 重试` → warn；`:239` 回显捕获到的 ffmpeg 尾段是第三方原始输出，保持原文、直接 `sys.stdout.write("  " + "\n  ".join(cp.stdout.strip().splitlines()[-4:]) + "\n")` 并 flush，不加时间戳/标签；成片完成 → info；`SystemExit` 文案去掉旧 `[错误]` 前缀，由 `run_cli` 加级别 |
| `services/subtitles.py` | `字幕` | 固定 `get_logger("字幕")`；`:183` 的 fonts_dir 提示 → warn；写入/完成等 → info（本文件没有 `SystemExit`，无需处理） |
| `services/memory.py` | `记忆` | 固定 `get_logger("记忆")`；5 处日志全为 warn（同步读取/写入补分失败、清理失败，不显示阶段）；`SystemExit` 去旧前缀；不新增 `log` 参数 |
| `services/models_db.py` | `模型` | `ModelTable.sync(self, log=None)` / 模块 `sync(path=None, log=None)` 为静默型（None 不输出），注入 Logger 时内部 `if log: log.info(...)`；`set_fast` 的 warn 用模块内 `get_logger("模型")`；`modelhub/__main__.py` 的 `db sync` 显式传 `get_logger("模型")`；`main.py:245`、`check_engines.py:89` 保持 `models_db.sync()` 静默 |
| `services/work_lock.py` | `清理` | 固定 `get_logger("清理")`；无法加锁/写标记/移除标记的失败兜底全为 warn；不改函数签名 |
| `videosub/modelhub/params.py` | — | 删除 `:16` 无用的 `from ..utils.util import log`；该模块不调用日志，不保留模块级 `log`，无需其它改动 |
| `videosub/modelhub/adapters/nllb-200-3-3b.py` | `翻译` | 该文件直接 `from ...utils.util import log`，改为模块级 `get_logger("翻译")`；`[NLLB]` 标签并入正文；其余 `log=` 形参若存在只保留透传，不再作为模块级调用默认值 |
| `videosub/modelhub/adapters/cometkiwi-wmt22.py` | `打分` | 同上做法，模块级 `get_logger("打分")`；`[CometKiwi]` 并入正文；加载失败/打分失败 → warn 或 error 按语义 |
| `modelhub/adapters/base.py`、`roles.py` 的 `fetch`，`modelhub/fetch.py`、`download.py` | `下载`（默认） | 输出型 `fetch`/`fetch_one`/`hf_file`/`hf_snapshot` 的 `log=print` → `log=None` → `get_logger("下载")`；只接受 Logger；镜像回退/删掉坏文件等 → warn，plan/失败等按语义；`[get ]`/`[ok]`/`[skip]`/`[fail]` 标签并入正文。`roles.fetch` 内日志仍用传入的 `log` |
| `modelhub/__init__.py` 的 `apply(cfg, log=None, extra_engines=None)` | 静默型（`None` 不输出） | 调用方需要输出的显式传 Logger；`main` 的 `--print-models` 自行用 `模型` logger 打印；其余保持原样 |
| `db/sqlite.py`、`db/migrate.py`、`services/db_file.py` | 调用方注入 | 静默型：`connect(path, log=None)`、`prepare(path, log=None)`、`Store(path, *, soft=False, log=None)`、`migrate.run(conn, log=None, ...)`/`_apply(conn, path, sha, log)` 保持 `None` = 不输出；sqlite 与 migrate 共用同一个传入 Logger（消息改 `.info`，`[db]`/`[迁移]` 并入正文）；`cli/migrate.py` 传 `get_logger("迁移")`（两行都 `[迁移]`）；`pipelines/main.py` 的 `db_file.prepare(log=get_logger("数据库"))`（`services/db_file.py` 透传，两行都 `[数据库]`）；其余调用点（如 `models_db`、`memory` 构造 Store）继续不传 |
| `videosub/migrations/`（全部已存在文件，含 0001、0003、0005） | 不改 | 历史迁移内容与 SHA 一律不动；`up(conn, log)` 保持可调用对象约定，`migrate._apply` 只在调用 `up` 时传 `log or _quiet`；`Logger.__call__` 兼容旧 `log(...)` 并去旧 `[迁移]` 前缀；`_quiet` 原样吞掉参数 |
| `modelhub/__main__.py` | `模型`（`fetch` 子命令内的下载行用 `下载`） | 所有自有打印改 `get_logger("模型")` 的 logger 行（list 表格、verify、db list/fast/sync、resolve、参数提示）；`db sync` 显式传 `get_logger("模型")`；`fetch` 调 `fetch.fetch` 不传 `log`（默认 `[下载]`）；**未知模型提示**（`:19-20`，在 `--json` 判断之前）改 `get_logger("模型").warn(...)`；只有 `--json` 分支的 `print(json.dumps(...))`（`:33`）保持原样；`list --json` 的 stdout 仍只有 JSON，警告在 stderr；无子命令的 `ap.print_help(); return 2` 保持帮助文本原样；`sys.exit(main())` → `run_cli` |
| `cli/doctor.py`、`cli/check_engines.py` | `体检` | 表格压平成日志行（每项一行，保留 OK/缺失、名称与关键数值）；section 标题改普通行；`check_engines` 的 `log=lambda *_: None` 改 `silent()`；`[OK]`/`[FAIL]` 标签改正文“通过/失败”，失败行 `error`（stderr）、通过行 `info`；`print("\n体检通过: …")` → `[体检] 体检通过: …`（空行去掉）；doctor 问题项 warn、让退出码非 0 的结论 error；`check_engines` 的跳过行（如 `跳过不支持的翻译模型: nllb`）为 `[警告]` stderr，已禁用提示保持 `[错误]` stderr，无可用体检模型（`没有可体检的 GGUF 翻译模型。`，退出 1）为 `[错误]` stderr；退出码不变 |
| `cli/migrate.py` | `迁移` | `--status` / `--check` 每行一个迁移状态改成日志行；执行路径的迁移输出与汇总统一；`db.prepare(path, log=get_logger("迁移"))`；失败/失败结论 error；退出码不变 |
| `cli/fetch_models.py` | `下载` | 参数校验失败（未知角色、角色无启用模型、catalog 无此名）→ `error` 写 stderr；成功路径由 `fetch.fetch(names, …)` 的默认 `下载` logger 输出；退出码不变 |
| `cli/gen_env_example.py` | `环境` | `[ok]` 等信息行改 `环境` info；`[不一致]` 等令检查失败的行改 error；`[写入]` info；退出码不变 |
| `cli/sync.py` | `同步` | 按第 2 节同步规则：`_model_ids`、`main` 内改用 `get_logger("同步")`；警告/错误按级别，`failed` 带后缀汇总改用 `error`；退出码保持（2/1/0） |
| `cli/zhsub.py`、`cli/_args.py` 及各入口 `__main__` | — | `_args` 的 `SystemExit` 文本去掉旧前缀；入口包 `run_cli`；argparse 的帮助与用法保持原样（`--help`、参数错误、`modelhub` 无子命令的 help） |

`main.py` 逐段说明（行号以当前工作区为准）：

- 模块级 `log = get_logger("启动")`：启动与选引擎段的信息/错误走它（如 `翻译引擎: …`、`:167` 记忆库未启用 → error、`:232-233` 数据库失败两行 → error、`:239` require_roles 失败 → error、`:247` 模型表同步失败 → 模型 warn 需另取 `get_logger("模型")`）。对需要其它阶段的行，在函数内用 `get_logger(阶段)`，不改写模块级 `log` 的阶段。
- `collect_targets`（`:77/81/96`）→ `视频` warn；`_run_child`（`:132`）→ `视频` info，`:136` → 视频 warn，`:139` → 视频 error。
- `run()` 分支：`--memory-report`（`:167-181`）→ `记忆`（`:167` error、其余 info，`:181` warn）；`--clean-work`（`:210/213`）→ `清理`（210 warn、213 info）；`--print-models`（`:220`）→ `模型` info；无参数的两行用法（`:224-225`）→ `启动` info；`:263/268/282/286/300/311/316` 的选引擎/模型错误与 `:306`、`:313` 的跳过 → `模型` logger 的 error/warn；`:274` → `启动` info。
- 启动摘要（`:370-404`）→ `启动` info；其中 `:393` 无目标 → `报告` info。`run()` 尾部与循环：`:407` 每视频头 → `视频` info；`:429` SystemExit 文本 → `视频` error；`:433` traceback → `视频` error；`:434` → `视频` error；`:441` 完成汇总 → `报告` info。`--fix-scores` 分支交给 `scoring.fix_scores`（`打分`）。
- `main.py` 模块级 `log` 由既有测试 `mock.patch.object(main, "log")` 保留；它只覆盖走这个属性的调用（见第 5 节模块级 `log` 约定）。

补充约束：

- 子进程 `--child` 与父进程走同一套模块与入口，不另设日志格式；子进程的 stdout/stderr 仍被父进程继承。
- 任务推进保持“每条一行、写完即刷”。循环里的进度按原节流频率输出，每条一个时间；不引入 `\r` 覆盖行、进度条库或后台线程。
- 业务错误原本通过 `SystemExit` 文本上抛的，继续上抛，由上层或 `run_cli` 统一变成错误行；已经 `return` 非 0 的路径不改成抛异常，退出码全部保持原值。
- `SystemExit` 消息、日志文案中的旧 `[错误]` / `[失败]` 前缀逐个去掉，不留双重标签；`run_cli` 捕获字符串 `SystemExit` 时也先去掉旧 `[错误]` 前缀。
- 日志迁移不改变业务逻辑与分支条件（包括 `sync_remote` 的停手标志、重试与返回码）；`quota_notice()` 的文本内容不改。
- 第三方原始输出的边界：`media.py:239` 捕获后回显的 ffmpeg 尾段与 `media.py` 调用 ffmpeg 的 stderr 继承不改其原文与不加落盘/静默改造；它们不是 logger 行，验收正则不套在它们上（验收时以本程序 logger 行为准）。

### 4. `log` 注入参数的两类契约与历史迁移

| 函数（现状 → 新契约） | 新契约 |
|---|---|
| `services/llm.py`：`LocalLLM.__init__(cfg, log=None, …)`、`get_llm(cfg, log=None, …)`（旧默认 `print`；未列出的既有参数 `path`、`role`、`gpu_layers`、`label`、`protocol` 等全部保留） | 输出型：`None` → `get_logger("模型")`；接受 Logger；`translate` 传 `翻译`、`clean` 传 `清洗`、`check_engines` 传 `silent()` |
| `modelhub/fetch.py`：`fetch_one(name, log=None, dry_run=False, force=False)`、`fetch(names, log=None, …)`（旧默认 `print`） | 输出型：`None` → `get_logger("下载")`；只接受 Logger |
| `modelhub/download.py`：`hf_file(meta, log=None, force=False)`、`hf_snapshot(meta, log=None, force=False)`（旧默认 `print`） | 输出型：同上，默认 `下载` |
| `modelhub/adapters/base.py`：`fetch(self, log=None, dry_run=False, force=False)`；`modelhub/adapters/roles.py` 同名 `fetch`（旧默认 `print`） | 输出型：同上，默认 `下载` |
| `modelhub.apply(cfg, log=None, extra_engines=None)` | 静默型：保持 `None` = 不输出；需要输出的调用方显式传 Logger（`check_engines` 传 `silent()`；`main --print-models` 自己用 `模型` logger 打印） |
| `services/models_db.py`：`ModelTable.sync(self, log=None)`、模块 `sync(path=None, log=None)`（内部 `if log:`） | 静默型：`None` = 不输出；`modelhub/__main__.py` 的 `db sync` 显式传 `get_logger("模型")`；内部 `log(...)` 改 `log.info(...)`（调用前 `if log` 保留）；`set_fast` 的 warn 固定用 `模型` |
| `db/sqlite.py`：`connect(path, log=None)`、`prepare(path, log=None)`、`Store(path, *, soft=False, log=None)`；`db/migrate.py`：`run(conn, log=None, ...)`、`_apply(conn, path, sha, log)`（旧内部 `if log: log(...)`） | 静默型：`None` = 不输出；sqlite 与 migrate 共用调用方传入的同一个 Logger；`cli/migrate.py` 传 `get_logger("迁移")`；`pipelines/main.py` 的 `db_file.prepare(log=get_logger("数据库"))`；内部改 `log.info(...)`；`_apply` 调 `up` 时传 `log or _quiet` |
| `videosub/migrations/0001_prepare_legacy.py:41`、`0003_import_legacy.py:167` 等 `up(conn, log)` | **不得修改这些文件**；`log` 始终是可调用对象（`Logger` 或 `migrate._quiet`）；`Logger.__call__` 转 info 并去掉冻结文案里的旧 `[迁移]` 前缀；`_quiet` 原样吞掉参数（不调 `.info`） |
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
  - 归一化：多行 → 同标签多条记录、空消息丢弃、首尾空白/行尾空白去掉、空行跳过；`Logger.__call__` 去掉旧 `[迁移]` 前缀；旧 `[错误]` 前缀由调用点去掉的回归。
  - 词表：未知阶段抛 `ValueError`；`silent()` 不输出；`__call__` 等同 info。
  - `run_cli`：字符串 `SystemExit` → 错误行 + 退出码 1；整数 `SystemExit(2)` → 无额外输出、2；未捕获异常 → 错误行 + 逐行带标签 traceback + 1；`KeyboardInterrupt` → `[警告] 已中断` + 130；正常返回值原样。
  - `_run_child`（或等价父进程处理）捕获 `KeyboardInterrupt` 的行为测试：输出 `[警告] 已中断`、返回 130、父进程计一次失败并继续其它视频、最终退出码 2。
  - 代表性报表：`modelhub list --json` 的 stdout 仍可 `json.loads` 且无日志前缀；`modelhub list` / `verify`、`doctor`、`migrate --status`、`zhsub --print-models` 的 stdout 每行匹配 `^\d{2}:\d{2}:\d{2} \[[^]]+\] .+$`（标签为词表阶段），错误只出现在 stderr（mock 固定环境数据）。
  - **`modelhub list --json` + 未知模型**：stdout 可 `json.loads` 且无日志前缀，未知模型提示在 stderr 且为 `[警告]` 行（这是新增的必测场景）。
  - 报表豁免：argparse `--help`/用法错误、`modelhub` 无子命令的帮助、第三方/ffmpeg 原始输出（含 `media.py:239` 回显）、`--json` 机器输出不属于日志行，验收正则只适用于本程序 logger 与 `run_cli` 写出的行；不靠放宽正则掩盖漏迁移。
  - 约定守卫：用 AST 扫 `cli/` 与 `videosub/`（排除 tests、`utils/log.py` 的写入口与 `modelhub/__main__.py:33` 的 `--json` print）不得直接调用 `print(`；`media.py:239` 的 ffmpeg 原始回显用 `sys.stdout.write`，不属 print 守卫的豁免名单。AST 同时检查 `ImportFrom` 与属性引用等导入形式，不得再出现对已删 `util.log` / `hr` 的引用（包括 `videosub/modelhub/params.py:16` 的无用导入）；已迁移源码（除 `videosub/migrations/` 历史文件、tests、日志模块的旧前缀归一化逻辑）不得再以旧方括号标签作为消息开头。

- **模块级 `log` 兼容属性（新增约定）**：原本 `from ...utils.util import log` 的模块迁移后保留一个模块级 `log = get_logger(<该文件主阶段>)`，以免既有的 `mock.patch.object(模块, "log")` 出现 AttributeError，并让走该属性的输出仍可被压住。主阶段例：`main`→`启动`、`steps`→`视频`、`asr`→`识别`、`clean`→`清洗`、`translate`→`翻译`、`scoring`→`打分`、`best`→`记忆`、`report`→`报告`、`sync_remote`→`同步`、`fast`/`standard`/`resident`→`翻译`、`media`→`烧字幕`、`subtitles`→`字幕`、`memory`→`记忆`、`models_db`→`模型`、`work_lock`→`清理`、两个直连 `util.log` 的 adapter（nllb→`翻译`、cometkiwi→`打分`）。需要其它阶段的函数自行 `get_logger(阶段)`，不改模块级 `log` 的阶段。`videosub/modelhub/params.py:16` 是无用导入，直接删除即可，不设模块级 `log`。
- 因此 `mock.patch.object(模块, "log")` 只拦截通过该属性输出的调用，**不再保证压住该模块全部输出**；要断言输出的用例一律重定向 stdout/stderr（或对目标 Logger 打桩），仅压噪音的 patch 可保留也可换成重定向。具体：`test_sync.py:855-857` 的 `assertIn("invalid_score", str(log.call_args_list))` 改成 `log.info.call_args_list`（该提示来自 `sync_remote.py:268` 的 info 拒绝行；`sync_remote` 所有输出仍走模块级 `log`），或改为捕获 stdout 断言正文；`test_best.py:364/381` 的 `mock.patch.object(scoring, "log")`（或等价 patch）仍可压住 `fix_scores` 的输出（`rescore_rejected` 另用 `get_logger("同步")`，不走 `scoring.log`）；`test_translation_retry.py:46` 的 `mock.patch.object(pipeline, "log")` 仍适用于 `translate.py`；`test_work_lock.py:66` 的 clean_work 分支与 `test_sync_isolation.py:129` 的 `_run_child` 行不再走 `main.log`（它们分别为 `清理` / `视频`），改为重定向两条流或对对应 Logger 打桩，断言不变。

- 既有测试修订清单（逐文件，按新流向与新格式，断言强度不降低）：
  - `test_fetch.py`（**回调协议改写，非流捕获**）：约 20 处用例把 `logs.append` / `print` / 局部 `def log(msg)` / `lambda` 当 `log` 参数并断言旧 `[skip]` / `[plan]` / `[fail]` / `ALL DONE` 文案（如 :20-26、:28-40、:42-54、:56-68、:78-103、:111-118、:121-145、:147-166、:168-184、:186-202、:204-224 等）。改为传真实 `Logger` 并 `redirect_stdout`/`redirect_stderr` 捕获（或带 `info/warn/error` 的 stub 校验转发），不再断言旧方括号标签，改为断言语义化新文案（如下载计划、跳过原因、失败摘要、最终统计）；`mhcli.main(["fetch", ...])` 处 mock 的 `assert_called_once_with(log=...)` 去掉 `log=` 关键字（新默认 `None`），仍保留“未传 log”的验证。原覆盖场景（空列表、已存在跳过、dry-run/force 计划、下载成功/失败/最终汇总、校验等）不得减少。
  - `test_sync_isolation.py`：
    - `SyncLockFailureTests`（:78-95）：只捕获 stdout 并断言 `手动同步未执行`、`IsADirectoryError`；改捕获 stdout+stderr，在 stderr 断言这两段错误正文（含 `[错误]` 行），`return 1`、无 Traceback、未调用 stats/pushes 的断言不变。
    - `ChildHandoffTests`（:124-142）：:129 的 `mock.patch.object(main, "log")` 仅压噪音；`_run_child` 的启动行进 `视频` logger 后，补 `redirect_stdout`/`redirect_stderr`（或改 patch 目标），命令与参数断言不变。
    - `IsolatedMainTests`（:207-646）：公共 `_run_main`（:235-270）的 `:268` 目前只 `redirect_stdout`，改为同时捕获 stdout 与 stderr（可返回两者）；配额相关用例 :513-553、:555-582、:584-606、:608-628、:630-646（另有 :528-646 内断言）改为：`quota_notice().splitlines()` 三行各出现在 stderr 且为 `^\d{2}:\d{2}:\d{2} \[警告\] ` + 对应正文，整体只出现一次；配额出现顺序与 stdout 的 `完成:` / `没有需要处理的视频` 行按合并输出或两条记录的时间比较（同秒需按写序）；不再断言旧的 `[同步] 启动同步：…（读取配额）…` 等带方括号前缀的文案，改按新级别标签与消息正文断言；其它信息行仍在 stdout。
    - `SyncCliQuotaTests`（:649-811）：`_run_cli`（:661-665）的 `:664` 只 `redirect_stdout`，改为同时捕获两流；startup 用例（:679-699）断言 `启动同步失败；本次不推送…` 和配额提示在 stderr 且为 `[错误]` / `[警告]`，配额三行各 `[警告]`、`quota_notice()` 出现一次；push 用例（:701-727）的配额警告行在 stderr、正文去掉旧 `[同步]` 前缀；non-quota / success / started-false / summary 用例（:729-751、:753-766、:768-786、:788-811）按新流向找 error/warn 行（stderr）与 info 汇总行（stdout），断言消息正文、quota 提示只写一次、退出码与状态标志不变。
  - `test_sync.py`：
    - `SyncFlowTests.test_rejected_tr_stays_pending_while_valid_rows_and_batches_continue`（:839-873）：:855 的 `mock.patch.object(sync_remote, "log")` 保留（模块级 Logger 属性），:857 改断言 `log.info.call_args_list`（`invalid_score` 来自 info 级拒绝提示），或改为捕获 stdout 断言正文；其余 pending/批量断言不变。
    - `NoMemoryMainTests`（:1110-1239）：:1130、:1154、:1174、:1199、:1231 五个用例只 `mock.patch("sys.stdout", new=out)` 并断言 `--{option} 指定的模型已停用`、停用原因/`未提供停用原因`、`文件不存在，跳过` 等；改为同时捕获 stdout 与 stderr（如 `redirect_stdout(out)` + `redirect_stderr(err)` 或 `ExitStack`），错误断言在 stderr（`[错误]` 行 + 正文），警告断言在 stderr（`[警告]` 行 + 正文），info 仍在 stdout；`return 1` 等退出码断言不变。
    - `QuotaRuntimeTests.test_quota_notice_once_is_thread_safe_with_barrier`（:1520-1547）：把 `mock.patch.object(sync_remote, "log", side_effect=fake_log)`（旧回调）改为捕获 stderr（每线程/整体）或 `mock.patch.object(sync_remote.log, "warn")`，断言三行配额提示只输出一次、线程安全；同步障碍/释放顺序不变。
    - `SyncFlowTests.test_push_lines_quota_stops_all_later_remote_work_even_across_midnight`（:1346-1378，**整个方法**）：两段 `redirect_stdout(out)`（:1352、:1367）都改为双流捕获（沿用同一个累计 stderr 缓冲，或第二段用独立缓冲断言 0 新增）。:1357 与 :1375 的 `out.getvalue().count(quota_notice()) == 1` 改为：`quota_notice().splitlines()` 的三行正文各自在 stderr 中匹配到带时间戳的 `[警告]` 行，累计各恰出现一次（同一缓冲）或第二段不再新增；:1358-1359 的 `[同步] 推送 line：…本轮不再推送` 改在 stderr 断言 `[警告]` 行（消息正文去旧前缀），stdout 不再出现该旧 `[同步]` 行；保留 quota_exceeded / quota_notice_shown / pending_lines / pending_trs 与 pushes 计数等断言。
    - `QuotaRecoveryFlowTests.test_partial_success_quota_rerun_pulls_committed_batch_and_pushes_tail`（:1916-2028）：out1/out2/out3 的 `redirect_stdout` 改成同时捕获两流；`out1.count(quota_notice()) == 1` 的断言改为在第一次运行的 stderr 中计数为 1（三行 `[警告]`），out2/out3 的 stderr 中不再出现；`[同步]` 前缀断言改为正文；其余本地状态与推送批次数断言不变。
    - PLAN-2 已列出的其余同步用例同样改为双流捕获并按级别断言：:1322-1337、:1386-1399、:1415-1421、:1431-1439、:1454-1462、:1484-1518（`_log_stop` 直接调用、`quota_notice_once`、`_reset` 后状态、重复提示计数、`_log_stop(..., RemoteError("boom"))` 文案 → error 行）、:1601-1641、:1714-1744、:1770-1785（`count("推送 tr:m1：") == 1` 正文断言）、:1799-1831（锁失败警告与 `count("[同步]") == 1` 改正文/级别断言）、:1846-1855；:1559-1641 等真实线程用例里的 `redirect_stdout(out)` 同样需覆盖 stderr 的配额行；:1467-1480 对 `quota_notice()` 纯文本内容的断言保持不变（函数仍返回原文）。
  - `test_db.py`：
    - `MigrationPreflight`（:1194-1308）：`test_standard_and_fast_prepare_before_planning`（:1225-1269）的 `:1265-1269` 只捕获 stdout 并断言 `数据库启动检查失败`；改为同时捕获两流，该错误行与提示行在 stderr（`[错误]` 行 + 正文），返回 1 不变。`test_cli_apply_status_check_and_failures`（:1271-1308）用 `subprocess.run(..., capture_output=True)` 并只做子串断言（`pending` in stdout、`不一致` in stderr、无 Traceback），保持可用，无需改写。
    - `ModelRoles`（:1311-1353，:1355-1364 是后续 helper）：`test_pipeline_refuses_to_start_without_a_role`（:1337-1353）的 `:1349-1353` 只捕获 stdout，断言 `一个都没找到`；改为捕获两流并在 stderr 断言错误行正文；返回 1 不变。
    - `Doctor`（:1369-1446）：`_run`（:1369-1380）目前只 `redirect_stdout`，改为同时捕获 stdout+stderr 并返回两者；`test_missing_role_is_reported`（:1382-1387）的 `对齐器`、`的 pattern`、`六类模型` 改在 stderr 断言（问题项 → warning，失败结论 → error）；`test_all_present_passes`（:1389-1393）的 `体检通过`、`库还没建` 仍在 stdout info；`test_probe_creation_failure_is_reported_with_nonzero_exit`（:1417-1432）的 `probe denied`、`有需要处理的项目：数据目录` 改在 stderr 断言；其余探针用例中 `:1395-1404`、`:1407-1414` 两个成功探针不断言输出（建议顺手补 `redirect_stderr` 防噪音，断言不变），而 **`:1434-1446` 的探针写入/刷新失败用例必改**：它直接调用 `check_home()`，当前只 `redirect_stdout` 并断言 `probe failed`；改为双流捕获，在 stderr 断言带时间戳的 `[警告]` 行含 `probe failed`（stdout 无此文本），`assertFalse(check_home())` 与 `context.__exit__.assert_called_once()`（:1444-1445）保持不变；该行级别是警告（doctor 问题项为 warn），不是错误。
    - `CheckEnginesCli`（:1459-1552）：`_run`（:1460-1482）现返回 `out+err` 合并串（:1482）→ 改为分别返回 stdout/stderr，并同步更新该类所有调用点；:1492（全通过用例 :1484-1492）的 `assertNotIn("[FAIL]", out)` 是负断言，改为两流均不含失败正文/失败标记（该场景没有失败行，不要求 err 出现失败）；:1502（失败用例）改断言失败正文在 stderr 且为 `[错误]` 行；:1508 的禁用提示 `[错误] … pending …` 现状已是 error/stderr，改为断言 stderr 有 `[错误]` 行且含 `pending`、stdout 不含该错误（保留代码现状，不要改成 info）；:1523 的 `跳过不支持的翻译模型: nllb` 为 `[警告]` stderr，随后 `没有可体检的 GGUF 翻译模型。`（return 1）为 `[错误]` stderr；:1532 的旧 `[错误] hy_mt` 断言改为新错误标题/正文在 stderr；退出码与 `record_check` 调用断言不变。
    - `FetchCli`（:1554-1618）：`_run`（:1557-1578）已同时捕获 out+err；各用例（:1580-1618）中旧 `[skip]`/`[plan]`/`[fail]`/`[错误]` 文案改新正文并按级别查对应流；退出码不变。
    - 原 PLAN-2 误写的 migrate/CheckEngines 行段作废：以本清单为准。
  - `test_best.py`：`FixScoresConnectionTests`（:350-367 的 :364、:369-387 的 :381）`mock.patch.object(scoring, "log")` 仅压噪音，保留（`fix_scores` 走 `scoring.log`）或改重定向两流。`StartupRepairTests._run_to_hf`（:425-475）的 :466 仅 `mock.patch("sys.stdout", new=io.StringIO())` 且不断言输出；Logger 在写出时动态取 `sys.stdout`，stdout 的 info 仍被压住，stderr 警告最多让测试输出变吵，**可选**补 `redirect_stderr`，不列为必改。
  - `test_platform.py`（:190-213，尤其 :200-207）：`test_glyphs_render` 用 `subprocess.run([FFMPEG, ...], capture_output=True)`，局部变量 `log` 是 ffmpeg 的 stderr 解码文本，断言的是 ffmpeg 原始输出与像素；本程序日志迁移不改第三方原始输出，**不列为需改**。
  - **不用改**的迁移协议回归：`test_model_file_migration.py`（:40、:48、:51、:62 传 `lambda *_: None` 给合成 `up`）与 `test_db.py:155`（`def up(conn, log=print)`）——`up` 的 `log` 仍是可调用对象，`migrate.run(conn, log=None)` 仍传 `_quiet`，这些测试应原样通过；另加一条“旧迁移文件内容/SHA 未被修改”的验收检查。
- 统一做法：凡因旧流向而断言旧前缀的测试，改成重定向两条流（用 `contextlib.redirect_stdout` 与 `redirect_stderr`，或用 `ExitStack`），断言基于消息正文与级别/标签，取消息时可去掉时间戳前缀；不删除断言、不放宽到只检查非空。行号以当前工作区为准，实现后如漂移按类名/方法名定位。

## 实施步骤

1. 基础：新增 `videosub/utils/log.py`（格式、三级、阶段词表、`run_cli`、`silent`、`format_line`、`Logger.__call__` 迁移前缀归一化）与 `videosub/tests/test_log.py`；不动调用点与迁移文件。跑新单测。
2. 迁移主管线：`pipelines/`、`services/`、`modelhub` 内部（fetch/download/roles/adapters 的日志部分）、`db/`；**不改 `videosub/migrations/` 任何文件**；按第 3 节逐文件阶段表落点（含 `main.py` 各段、`steps.py` 各函数、`scoring.py` 两种阶段、`media.py` 的烧字幕与回显、`models_db`/db 注入）；`main.py` 的 traceback、`SystemExit` 与 `_run_child` 出口统一；`util.py` 旧接口暂留给尚未迁移的调用点。跑现有单测与主管线入口的 `--help` / `--print-models`。
3. 迁移 CLI 与 modelhub 报表：`cli/` 各脚本、`videosub/modelhub/__main__.py`、`_args.py`；每行报表改成日志行，`--json` 分支不动（未知模型 `warn` 到 stderr）；入口接 `run_cli`；按新流向更新既有测试（sync/db 优先，再 fetch/best/platform 的说明），并补“未知模型 + --json”等用例。
4. 收尾：删除 `util.py` 的 `log` / `hr` / `_init_console`，删除 `videosub/modelhub/params.py:16` 的无用 `util.log` 导入，全仓扫残留导入（含 `ImportFrom` 等导入形式）与 `print`；加 AST 守卫测试；确认 `videosub/migrations/` 的 diff 为空；更新文档与 AGENTS 规则；全量验证与冒烟。

- 每批完成停下汇报改动与验证结果，等明确指令再做下一批；计划确认不等于批准执行。开工前先按批列出要改的文件与验证命令。

## 详细验收标准

1. 格式与三级：本程序写出的 stdout 日志行匹配 `^\d{2}:\d{2}:\d{2} \[<阶段>\] .+$`（阶段在词表内）；stderr 只出现 `[警告]` / `[错误]` 日志行（`^\d{2}:\d{2}:\d{2} \[(警告|错误)\] .+$`）；两者都没有空行、`===` 横幅、旧 `[1/3]` / `⚠` / `✔` 装饰；时间取本地时间、每行取值、补零。
2. 流向：一次正常运行的普通信息全在 stdout，警告与错误全在 stderr；单独重定向 stdout 后仍是统一日志行；`2>&1` 合流时行序与操作顺序一致（每条 flush）。
3. 覆盖：主管线父进程与 `--child` 子进程共用同一格式；`cli/` 全部脚本与 `modelhub` 子命令都有统一输出；报表项（doctor、migrate --status/--check、check_engines、--print-models、--memory-report、modelhub list/verify/db/resolve/fetch）逐行统一；`modelhub list --json` 的 stdout 可被 `json.loads` 且不含日志前缀；未知模型 + `--json` 时警告在 stderr、为 `[警告]` 行，stdout 仍只有可解析 JSON。**豁免**：argparse `--help`/用法错误（含 modelhub 无子命令的 help）、第三方原生库与 ffmpeg 原始输出（含 `media.py:239` 回显的尾段）、`--json` 机器输出；验收正则只套在本程序 logger 与 `run_cli` 的行上。
4. 级别语义：既有可继续的非终态跳过、降级、兜底改为 `[警告]`（抽查：显存不足改 CPU、跳过非视频、单批失败兜底、模型表同步失败、未评分数提示、配额提示三行、`_log_stop` 的配额与锁停推行、烧字幕编码器失败回退重试、`check_engines` 跳过不支持的翻译模型）；既有失败出口（未知引擎、缺模型、数据库启动检查失败、子进程失败、未捕获异常、`_log_stop` 的其它异常、`cli/sync.py` 的非 0 出口与失败汇总、`check_engines` 的已禁用模型与无可用体检模型）为 `[错误]`；其中命令前置条件失败、以非 0 退出的含「跳过」文案（`cli/sync.py:60-62` 未配置返回 2、`:66-68` 记忆库没打开返回 1）是 `[错误]`，不按警告处理；警告与错误行不带阶段标签；级别判定单测覆盖 4 条语义与同步样例。
5. 退出码不变：doctor 0/1、migrate --status 0/1（`--check` 未就绪 1）、modelhub resolve 未知模型 2、check_engines 失败 1、zhsub 无参数 1、子进程失败 2；`cli/sync.py` 未配置 2、未找到模型/记忆库没打开等原码保持，`push_failed`（含配额）或锁异常仍返回 1（`_log_stop` 的 warn 与最终 error 汇总并存），成功 0；传播到 `run_cli` 的 `KeyboardInterrupt` → 130；`_run_child` 捕获路径返回 130、父进程最终 2 不变；argparse 的 `--help` 与参数错误文本保持原样。
6. 工程验证：`python -m compileall -q cli videosub` 通过；`python -m unittest discover -s videosub/tests -v` 全部通过（含新的 `test_log.py`）；`git diff` 不触及 `modelhub/fingerprint.py`，也不触及 `videosub/migrations/`（所有历史迁移文件 SHA 不变），同一 cfg 下改动前后的 `clean_fingerprint` / `translate_fingerprint` 结果一致；对七个入口 `zhsub、doctor、migrate、check_engines、fetch_models、gen_env_example、sync` 逐个运行 `python "cli/<入口>.py" --help`（例如 `for n in zhsub doctor migrate check_engines fetch_models gen_env_example sync; do python "cli/$n.py" --help || exit 1; done`）并确认逐个退出 0；不要用 `python cli/*.py`（会把 `_args.py`、`*.args.py` 也展开）。
7. 守卫：AST 扫描显示 `cli/`、`videosub/`（除 tests、`utils/log.py` 写入口、modelhub `--json` 的 print）没有直接 `print(`（`media.py:239` 的第三方回显用 `sys.stdout.write`）；AST 检查 `ImportFrom` 等导入形式，全仓没有 `util.log` / `hr` 的引用（含已删除 `videosub/modelhub/params.py:16` 的无用导入）；已迁移源码（除 `videosub/migrations/`、tests、日志模块的前缀归一化逻辑）不再以旧方括号标签（`[错误]`、`[失败]`、`[跳过]`、`[同步]` 等）作为消息开头；文档与 AGENTS 规则里旧的「util.log / 两级缩进」描述已更新。
8. 实跑命令并贴输出：`python zhsub.py --print-models`、`python -m videosub.modelhub db list`、`python -m videosub.modelhub list --json`（校验可解析）、`python -m videosub.modelhub list --json __none__`（或等价未知模型场景：stdout 可 `json.loads`，stderr 为 `[警告]` 行）、`python cli/doctor.py`、`python cli/migrate.py --status`、`python zhsub.py --memory-report`、`python cli/gen_env_example.py --check`；错误路径至少实跑一条（如 `python -m videosub.modelhub resolve __none__`）确认错误只在 stderr。如本机模型与显存可用，再跑一次短视频或带原语言字幕视频的最小主管线（含 `--child`），确认子进程输出同格式；不可用时在汇报里写明未做及原因。
9. 文档：`videosub/docs/usage.md` 的「命令行日志」与实现的格式、词表、级别、流向一致；不写修复过程或历史叙述。

## 风险与恢复方式

- 280 余处文案改写容易漏改或把级别/阶段判错 → 用第 3 节逐文件阶段表落地，AST 守卫、单测与逐 CLI 输出正则兜底；按批跑测试与入口冒烟。
- 普通信息走 stdout、警告与错误走 stderr，管道缓冲可能造成交错错序 → 每条 flush、模块级锁串行写单行；验收用 `2>&1` 检查时间戳与操作顺序。
- 多行消息（traceback、配额提示三行）拆行后行数变多，脚本若按旧整段文本 grep 会失效 → 拆行保留原文、每行带同一标签；现有测试按第 5 节清单改成按行/消息正文断言，强度不降低。
- `log` 参数协议变化：`None` 在输出型函数（llm/fetch/download/adapters.fetch）是默认阶段 logger、在静默型函数（db 层、Store、models_db.sync、modelhub.apply）是保持静默 → 逐函数列清（第 4 节），入口与测试按契约传 Logger/None；`check_engines` 用 `silent()`；迁移 `up` 保持可调用协议，`Logger.__call__` 兼容旧 `log(...)`。
- 模块级 `log` 被测试 patch 的假设变化：patch 模块 `log` 只压该属性调用；需要断言或压其它阶段输出的用例改双流捕获/对目标 Logger 打桩（第 5 节约定与清单），不要为了兼容把多阶段模块所有输出塞进一个阶段。
- 历史迁移不能改 → `videosub/migrations/` 全程不动，验收 `git diff` 为空与 SHA 不变；旧迁移文案由 `Logger.__call__` 去掉旧 `[迁移]` 前缀，保证单标签；若误改迁移文件会触发 SHA 校验启动失败，按 git 恢复原文件而不是改账本。
- `media.py:239` 回显的 ffmpeg 尾段若误走 Logger 会被加时间戳/多行标签，破坏第三方原始输出 → 固定用 `sys.stdout.write` 原文加 flush，不在 AST 守卫里把它当成本程序日志；`media.py` 其它自有行仍走 `烧字幕` logger。
- 先全量迁移再删 `util.log` / `hr`，删除后跑 AST 守卫与 compileall；残余引用会在单测或入口冒烟里暴露。
- 本单不改数据库结构、缓存指纹文件或写盘内容；改动只在本地工作区、按批验证，不提交（除非另行确认）；出现回归按 `git diff` 逐文件回退，不触碰用户数据与缓存。

## 待确认事项

- 无阻塞。已确认的决定见「目标与依据」；计划本身待审阅，确认计划不等于批准执行。
- 范围标注：v0.2.0 里程碑 PLAN-3 当前 `## 工单` 派生清单与各 TICKET「目标版本」一致的 6 张为 VZS-1、2、3、4、14、23（已入版）；VZS-5、6、15、22 的目标版本仍为「未排期」，列为待确认候选，不计入本版验收、依赖与发布条件。本计划不改任何工单的目标版本；VZS-15 若日后确认纳入，沿用本计划的格式与 helper、不另设开关。
- 里程碑 PLAN-1 中 VZS-14/VZS-15「stderr 输出、级别过滤」「去掉 tqdm、print、ffmpeg 等服务端细节噪音」的旧描述与用户确认口径不符；已由里程碑 PLAN-2/PLAN-3 修订，旧计划文件保留不改。
- 报表中“证书/工具版本/模型路径”等环境相关的具体数值与措辞由实现按现有文案保留，仅压平成单行；若实跑发现某条本程序输出既非日志也非豁免（argparse/JSON/第三方原始输出），按漏迁移处理而不是加入豁免。
