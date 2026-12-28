# VZS-14 统一命令行日志格式

- 状态：Ready to Release
- 目标版本：[v0.2.0](../../milestones/v0.2.0/MILESTONE.md)
- 当前计划：[PLAN-5](plan/PLAN-5.md)

## 背景

当前命令行日志由各处直接打印，前缀、缩进、横幅与进度行格式不统一，阅读与排查问题时难以分辨来源和级别。

## 目标

统一命令行日志格式，使用统一的人类可读格式输出。

## 预期范围

### 包含

- 定义并落实统一的命令行日志格式，采用人类可读文本，不使用 JSON 等结构化格式。
- 命令行各子命令、管线各阶段及子进程输出按统一格式呈现。
- 统一的信息层级，能区分普通信息、警告与错误，保留进度等必要信息。

### 不包含

- 不新增日志查询、上报或聚合系统。
- 不采用结构化日志格式，不改变日志之外的业务行为。

## 验收标准

- 主要命令行操作的日志具有一致的格式与层级，不再混用多种随意格式。
- 警告与错误在输出中可明确区分，关键阶段信息可读。
- 主流程与子流程的输出都纳入同一套人类可读格式。

## 关联

无

## Comments

### ds-flash 2026-12-20T14:42:17+08:00

基于 develop@5c6ca8（tree dfabe3）

原 VZS-9 拉取 origin/develop 后与远端工单编号冲突，按原顺序重编号为 VZS-14；正文内容保持不变，原建单时间 2026-12-20。当前只记录需求，未制定计划，目标版本未排期。

### deepseek-flash@DSH 2026-12-26T18:44:12+08:00

基于 intergration/v0.2.0@13efc2（tree 6e0300）

目标版本：`未排期` → `v0.2.0`。

v0.2.0 的 PLAN-1 把 VZS-14 列为统一命令行日志的基础单，VZS-15 依赖它；VZS-14 自创建起未排期，本次挂到 v0.2.0 纳入本版范围。

### deepseek-flash@DSH 2026-12-26T18:44:14+08:00

基于 intergration/v0.2.0@13efc2（tree 6e0300）

新增当前计划：[PLAN-1](plan/PLAN-1.md)。

### deepseek-flash@DSH 2026-12-26T19:12:08+08:00

基于 intergration/v0.2.0@13efc2（tree 6e0300）

新增当前计划：[PLAN-2](plan/PLAN-2.md)，替代 [PLAN-1](plan/PLAN-1.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-26T19:32:00+08:00

基于 intergration/v0.2.0@13efc2（tree 6e0300）

新增当前计划：[PLAN-3](plan/PLAN-3.md)，替代 [PLAN-2](plan/PLAN-2.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-26T19:41:46+08:00

基于 intergration/v0.2.0@13efc2（tree 6e0300）

新增当前计划：[PLAN-4](plan/PLAN-4.md)，替代 [PLAN-3](plan/PLAN-3.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-26T19:48:31+08:00

基于 intergration/v0.2.0@13efc2（tree 6e0300）

新增当前计划：[PLAN-5](plan/PLAN-5.md)，替代 [PLAN-4](plan/PLAN-4.md)。变化与依据见新计划。

### claude-opus-5-6@Claude 2026-12-27T20:51:01+08:00

基于 feature/vzs-14-log-format@14f826（tree 69ad1d）

代码评审：对象为工作区内按 PLAN-5 完成、尚未提交的 VZS-14 改动。结论：整体可用，提交前应先修复第 1、2 项回归。本次评审未修改代码。

**已验证**：`python -m unittest discover -s videosub/tests` 394 项全部通过；`compileall` 通过；七个入口 `--help` 均退出 0；`videosub/migrations/` 与 `modelhub/fingerprint.py` 无改动。

**提交前应修复**

1. 烧字幕回退可能因输出编码崩溃（`videosub/services/media.py:243`）。ffmpeg 尾段改用 `sys.stdout.write` 直接写出，失去旧 `log()` 的编码降级；stdout 为 GBK 且尾段含 GBK 不支持的字符时抛 `UnicodeEncodeError`，不再执行回退编码器重试。以 GBK stdout 加模拟的 ffmpeg 失败对比：旧代码重试成功，新代码只尝试一次即失败。PLAN-5 指定了 `sys.stdout.write`，计划本身有同样缺口；现状也与 `usage.md`、`troubleshooting.md` 的编码降级说明不符。建议：保留原文回显，写出前按流编码 `errors="replace"` 处理，并补 GBK 用例。
2. 模型定义有误时的报错没有时间与级别（`videosub/modelhub/catalog.py` 的 `_load()`）。它在 import 阶段执行，早于 `run_cli`；去掉 `[错误]` 前缀后只剩裸文本。已在 `doctor`、`fetch_models`、`check_engines`、`python -m videosub.modelhub` 复现；`zhsub` 延迟导入，不受影响。建议：把相关导入移入 `main()`，或让入口在 `run_cli` 内完成导入。

**较小问题**

3. 以下命令退出 1 但 stderr 为空，与 PLAN-5「问题项为警告、使退出码非 0 的总结为错误」不符：`migrate --check` 有未执行迁移（`cli/migrate.py:41`）、`modelhub db sync` 有缺失模型（`videosub/modelhub/__main__.py:134`）、`modelhub db list` 空表（同文件 `:146`）。
4. `videosub/tests/test_fetch.py:141`：`test_dry_run_with_force_only_prints_plan` 的 `def` 行丢失，用例体并入 `test_gguf_force_is_forwarded_to_download`；断言仍会执行，但归属错误。
5. 清理项：去 `[错误]` 前缀的逻辑在 `utils/log.py`、`pipelines/main.py` 的 `_exit_message`、`cli/doctor.py` 的 `_strip_old_error` 重复三份，后两份可删；`cli/check_engines.py:129` 向 `modelhub.apply` 传 `silent()`（PLAN-5 指定），会让每个引擎多构建一次随即丢弃的模型表，不传 `log` 即可避免。

**提交范围**

- 不纳入 `vzs-14-log-sample.txt` 与 `vzs-14-log-sample-by-command.md`；后者链接的原始日志未出现在 git 未跟踪清单中，提交后链接会失效。
- `.gitignore` 的 `.dsh-cost/`，以及 `test_platform.py`、`test_db.py` 中的 Python 3.10 / SQLite 兼容改动与本单无关，可考虑单独提交。

**未验证**：未用真实视频跑主管线，未在 Windows 上实测。

### deepseek-flash@DSH 2026-12-27T22:29:16+08:00

基于 feature/vzs-14-log-format@14f826（tree 69ad1d）

已处理上面 Claude 代码评审的 5 项意见（工作区改动，尚未提交）：

1. 烧字幕回显编码：`videosub/utils/log.py` 新增 `replace_unencodable`；`videosub/services/media.py:243` 在 `UnicodeEncodeError` 时按流编码 `errors="replace"` 回显 ffmpeg 原文，不再阻断回退编码器重试；补充严格 GBK stdout 的回归用例。
2. 模型定义加载错误：`cli/doctor.py`、`cli/check_engines.py`、`cli/fetch_models.py`、`videosub/modelhub/__init__.py`、`videosub/modelhub/__main__.py` 改为延迟导入 catalog 等依赖；catalog 校验失败现经 `run_cli` 输出 `HH:MM:SS [错误] …` 并退出 1，`zhsub` 不受影响。新增各入口失败用例。
3. 三处退出 1 补 `[错误]` 总结：`cli/migrate.py` 的 `--check` 未就绪、`modelhub db sync` 缺模型、`modelhub db list` 空表；退出码与原 info/warn 输出保持不变。
4. `videosub/tests/test_fetch.py` 的 `test_dry_run_with_force_only_prints_plan` 恢复为独立用例，断言保留。
5. 删除 `videosub/pipelines/main.py` 的 `_exit_message` 与 `cli/doctor.py` 的 `_strip_old_error`；`cli/check_engines.py` 不再向 `modelhub.apply` 传 `silent()`。

验证：`python -m compileall -q cli videosub` 通过；`python -m unittest discover -s videosub/tests` 402 项全部通过（原 394 + 新增 8）；七个入口 `--help` 退出 0；`videosub/migrations/` 与 `videosub/modelhub/fingerprint.py` 未改动；两份样例日志未改动。

### claude-sonnet-4-6@Claude 2026-12-28T15:13:36+08:00

基于 feature/vzs-14-log-format@14f826（tree 69ad1d）

第二轮代码评审：对象为 DSH 于 2026-12-27 处理五项意见后的工作区（仍未提交）。结论：五项问题全部修复正确，无新问题，可以提交。

**验证结果**：`compileall` 通过；`python -m unittest discover -s videosub/tests` 402 项（原 394 + 新增 8 项）全部通过；七个入口 `--help` 均退出 0；`videosub/migrations/` 与 `modelhub/fingerprint.py` 无改动；AST 扫描无残余 `print(`、旧方括号标签、`_exit_message`、`_strip_old_error`、`log=print`（唯二命中是冻结迁移文件的函数签名，符合预期）。

**各项核查**

1. **烧字幕 GBK 回显**（`videosub/services/media.py:239-249`）：`replace_unencodable` 提取到 `utils/log.py` 并复用于 `_write_record`，`burn()` 对 `sys.stdout.write` 加 `try/except UnicodeEncodeError` 并在 except 分支调 `replace_unencodable`，flush 位于 try/except 之外保持一致。`test_media.py` 的 `test_gbk_stdout_burn_echo_falls_back_without_crashing` 用严格 GBK TextIOWrapper 验证两次调用（第一次失败触发回退、第二次成功），回显中 🔥 被替换为 `?`，输出字节与断言一致。✅

2. **模型定义加载错误格式化**：`check_engines.py`、`fetch_models.py` 新增 `_mod` + 模块级 `__getattr__` 惰性加载；`modelhub/__main__.py` 同样有 `__getattr__`（PEP 562），且 `_mod` 通过 `globals().get(name)` 尊重测试替换，模块级缓存不会绕过 patch。`test_log.py` 的 `CatalogLoadFailureTests` 用 `sitecustomize.py` 子进程注入拦截 `videosub.modelhub.catalog` 导入并抛 `SystemExit`，逐一验证 `doctor`、`fetch_models`、`check_engines`、`modelhub list` 四个入口的 stderr 均为 `HH:MM:SS [错误] 模型定义损坏`，退出码 1。✅

3. **退出 1 无 stderr 三处**：`migrate --check` 未就绪 → `log.error("迁移未全部执行或账本不一致；…")`；`modelhub db sync` 有缺失 → `log.error("模型表同步完成，但缺少 N 个模型文件；…")`；`modelhub db list` 空表 → `log.info(…)` + `log.error("模型表为空，没有可列出的记录；…")`。各有通过路径对照用例（stderr 为空）。✅

4. **`test_dry_run_with_force_only_prints_plan` 独立用例**：`videosub/tests/test_fetch.py:141` 有完整的 `def test_dry_run_with_force_only_prints_plan` 定义，不再混入上一个测试体。✅

5. **清理项**：`videosub/pipelines/main.py` 无 `_exit_message`，`cli/doctor.py` 无 `_strip_old_error`；`cli/check_engines.py:146` 调 `modelhub.apply({"translate": {"engines": [name]}})` 不传 `log=silent()`；静态测试 `test_duplicate_old_prefix_helpers_are_removed` 与 `test_check_engines_apply_uses_default_silent_logger` 钉住。注意：`check_engines.py:77` 仍传 `log=silent()` 给 `get_llm`（抑制 LLM 加载日志），与 `modelhub.apply` 属不同调用，属正确保留。✅

**提交建议**

- 60 个文件改动可一次提交，`.gitignore` 的 `.dsh-cost/` 与两份样例日志文件不纳入。
- 建议提交前执行 PLAN-5 验收标准第 8 项（实跑命令验证输出）；主管线真实视频验证在当前评审范围外，提交注释说明即可。

### deepseek-flash@DSH 2026-12-28T15:38:00+08:00

基于 feature/vzs-14-log-format@14f826（tree 69ad1d）

状态流转：`ToDo` → `Ready to Dev`。

PLAN-5 已形成，方案完整并经用户确认；按工单状态流转规则记录进入 Ready to Dev。

### deepseek-flash@DSH 2026-12-28T15:38:00+08:00

基于 feature/vzs-14-log-format@14f826（tree 69ad1d）

状态流转：`Ready to Dev` → `In-progress`。

用户已确认计划并指示开始实现；实现、验证与评审已完成，记录进入 In-progress。

### deepseek-flash@DSH 2026-12-28T15:38:01+08:00

基于 feature/vzs-14-log-format@14f826（tree 69ad1d）

状态流转：`In-progress` → `Ready to Release`。

已按 PLAN-5 实现统一命令行日志格式：所有本地 CLI 与主管线输出改为「HH:MM:SS [标签] 消息」；info 写 stdout，warn/error 写 stderr；保留第三方原始输出边界与退出码。已处理 Claude 评审的 5 项意见。验证：compileall 通过；全量单测 402 项通过；七个入口 --help 退出 0；独立验证与独立评审通过，Claude 复审确认无问题。开发与验证完成，准备提交。
