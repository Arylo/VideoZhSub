# PLAN-14 循环评审技能支持计划与代码

- 制定时间：2026-12-30T02:36:00+08:00
- Git 基线：feature/vzs-36-loop-review@bbca71（tree dd7764）
- 工作区：未提交修改 26 项（HEAD tree 不包含）
- 替代计划：[PLAN-13](PLAN-13.md)

## 目标与依据

**本次相对上一版的修订（PLAN-14 相对 PLAN-13）**

作者逐条处置：F1-1 采纳——把 1.5 的 Node.js 最低版本改为 8.17+，与 loop-review 的 SKILL、README、select_plan.js 及旧版兼容口径一致；F1-2 采纳——把旧入口清理的检查范围限定为现行交付物，并明确历史计划、工单与评论的原文保留。另删除「待确认事项」中“仍停在计划阶段、等待开始实现”的过时表述；无功能范围变化。

VZS-36 要把只用于计划的 `plan-review-loop` 泛化为 `loop-review` 技能，支持 `/loop-review plan` 与 `/loop-review code`。计划模式用选择脚本判定目标：默认只选择一个未提交的 ticket 当前计划，候选不是恰好一个就退出；显式 ticket 或计划路径不看是否未提交。代码模式评审当前工作区相对 HEAD 的全部未提交改动。两种模式共用独立评审、独立复核、作者按证据处置、同一版双通过的门槛。技能不绑定具体宿主、agent、模型或工具，评审执行者按每轮独立性要求由当前环境提供。选择脚本提供 Python、Node.js、Bash、PowerShell 及 Windows `.bat` 入口；新技能另有 README，脚本目录另有 `scripts/AGENTS.md` 维护约定（`SKILL.md` 不引用、不读取它）。旧 `plan-review-loop` 入口删除。

已定边界：

- 代码模式只评当前工作区相对 HEAD 的未提交改动，不含 PR、提交范围或路径过滤；默认只读，只有用户明确要求时才修改代码并重审。
- 不自动暂存、提交、推送、合并，不改工单状态。实现前仍要等用户明确指令；评审通过不等于批准实现或提交。
- 计划只能由获授权的作者经 ticket 或 milestone CLI 写入，保留旧版。作者不能自评或改自己的评审结论。
- 保留此前用户授权的前置修复：`.agents/skills/ticket_core.py` 的 `plan_numbers.sort()` 一行已暂存，用于修复 PLAN-10 起编号校验的误报；不在本计划实施范围，也不能在后续提交前丢失。

## 详细方案

### 1. `loop-review` 技能包

#### 1.1 交付文件

- 新增 `.agents/skills/loop-review/SKILL.md`：跨宿主公共规则、计划模式与代码模式；其计划模式包含自足的 `### 1.5 计划选择脚本` 契约。不得写具体 agent 名、模型名或宿主专有参数占位符；从用户原始消息中 `/loop-review` 后的第一个词读取 `plan` 或 `code`，模式不明或目标不能唯一确定时先问。
- 新增 `.agents/skills/loop-review/README.md`：面向使用者说明背景及原因、用法、流程、两种模式差异与边界；不逐条复制规则、不写成开发经过。
- 新增 `.agents/skills/loop-review/scripts/AGENTS.md`：脚本维护约定。修改任一 `select_plan.*`（包括等价重构、注释或格式改动）或选择契约、测试、README 的脚本用法时，须在同一次改动中检查并同步四份独立实现、`.bat`、测试、`SKILL.md` 与 `README.md`；写明唯一规范是 SKILL 的 1.5，测试只是可执行验证，不在此复制第二套规则。
- 新增 `.agents/skills/loop-review/scripts/select_plan.py`、`select_plan.js`、`select_plan.sh`、`select_plan.ps1` 及 Windows 转发入口 `select_plan.bat`。
- 新增 `.agents/skills/loop-review/tests/test_select_plan.py`：标准库 unittest 在临时 Git 仓库验证各可用实现。
- 删除 `.agents/skills/plan-review-loop/SKILL.md` 及空目录；更新根 `README.md` 的技能索引为 `loop-review` 并删除旧入口链接。

本计划除 ticket/plan 自动产物外只改这些文件：新增 9 个、修改根 README 1 个、删除旧技能 1 个；不使用 `git add` 或 `git commit`。需要暂存时由用户另行明确决定。

#### 1.2 两种模式共用的评审循环

1. 对每个固定版本发起一次**评审**即计一轮：由一名全新、独立、只读的评审代理评审，给出「通过」或「需修订」。不得复用早前评审上下文，也不能由作者自评。
2. 只有**阻断**或**重要**问题阻塞通过；次要问题只记录，不单独触发新版或新一轮。评审员须给可核验的位置和证据；推测、风格偏好或无法确认的怀疑只列为「未验证/建议」，不能当阻断项。
3. 评审员结论「需修订」时本轮结束，不派复核员；作者处置后修订进入下一轮。结论「通过」时，才派另一名全新、独立、只读的复核员独立复核同一版。复核员「需修订」同样本轮未通过。
4. 作者逐条给出采纳、部分采纳或不采纳及依据，不得对每条意见无条件照改。只有仍有未解决的阻断/重要问题才升版；全部解决且同一版评审、复核均通过时结束。
5. **默认最多三轮**，提前通过即停。三轮结束仍没有同一版双通过，就停下汇报未解决项、证据摘要和可选决策；不自动开第四轮。用户明确要求延长时才继续。
6. 从第二轮起，可给新的评审员和复核员上一轮未解决的发现编号、作者处置及上一版到当前版的简短变更；不得提供历史计划、历史评审报告或作者草稿。他们重点核验修订和回归，不重做已确认且未改动的细节，但仍须独立阅读当前版并给结论。
7. 用户主动改变需求时暂停评审，先按新目标修订并重新固定版本；这不算评审失败，也不悄悄重置既有轮次计数，是否重启由用户明确决定。
8. 结束汇报：版本标识、用了几轮、每轮结论、采纳/不采纳的发现、未验证项，以及「通过不等于批准实现或提交」。暂停时如实说明阻塞点，不声称通过，不自行恢复。

#### 1.3 计划模式

- 入口 `/loop-review plan [TARGET]`。无 TARGET 时运行 1.5 的选择脚本；只有脚本退出 0 且 stdout 给出唯一路径才继续。零候选、多候选和错误都停下并转述原因，不启动评审员，不自行换算法。
- 显式 TARGET 可以是 ticket 编号（取其当前计划）或 `docs/tickets/.../plan/PLAN-<n>.md`、`docs/milestones/.../plan/PLAN-<n>.md` 路径；不要求未提交，不受其他 ticket 影响。默认自动选择只覆盖 ticket 当前计划，里程碑计划须显式给路径。
- 评审前读取当前计划全文、关联 TICKET、适用规则与必要源码；核对范围、步骤、验收、风险是否覆盖用户目标，计划事实是否与当前仓库一致，是否有不可执行或自相矛盾的承诺，并注明未验证项。
- 修订经 ticket 或 milestone CLI 写入下一号计划，开头写「本次相对上一版的修订」，采用/不采纳及理由可核对；保留旧版；写完运行对应 `check`。停在计划阶段，不改源码或状态。

#### 1.4 代码模式

- 入口 `/loop-review code`。评审对象是当前工作区相对 `HEAD` 的全部未提交改动：HEAD 有而工作区缺失为删除；HEAD 无而工作区有（含未追踪）为新增，给完整内容；类型、Unix 可执行位或原始字节不同为修改；其余不是改动。不得用 `git diff HEAD`/`git status` 的路径列表定义对象；index 里的旧快照和 index-only 路径不作为对象。被忽略且未追踪的文件不纳入。
- 输入固定为：用户请求、关联工单/计划与规则、HEAD 完整 commit 与 tree、版本标识、按上述定义得到的完整差异内容、作者已声明跑过的验证（不是独立验证）。
- 版本标识 = `HEAD=<完整提交>; tree=<完整 tree>; W=<摘要>`。`W` 由确定性字节串算 SHA-256：头部为 `loop-review-v1\nHEAD <commit>\nTREE <tree>\n`，随后按路径原始字节排序追加每个工作区存在路径的记录：`<TYPE> <len(path)> <len(data)> <x|->\n`、`path\0`、`data\0`。`F` 的 data 为文件原始字节，x 取 `lstat` 任一执行位（0o111）；`L` 的 data 为链接目标字节且 x 固定 `-`；工作区缺失的 `M` 的 data 空且 x 固定 `-`。`P` 为 HEAD 全路径与工作区实际存在路径（index+未追踪且未忽略）之并；仅 index 有而工作区无的路径不并入。收到或结束评审时 `W` 不一致即「版本已变」，结论无效，作者重新固定版本并从头换人评审。
- 只用不会写 `.git/index` 的只读操作固定输入；不得用可能触发外部 clean/process filter 的调用做比较。任何 Git 对象读取都设 `GIT_NO_LAZY_FETCH=1`，缺实际要读的对象就停止，不懒取、不联网、不写对象。`hash-object` 前按 1.5 检查 `filter` 属性及有效配置，存在外部 clean/process 驱动就拒绝，不执行。
- 评审员与复核员各自按同一规则重算 `W`；作者在评审期间不得改被审文件。默认只读；只有用户明确说「修到通过/改完再审」时作者才可按证据修改并重新固定版本，回到新的一轮。不得自动暂存、提交、推送、改分支历史或工单状态。

#### 1.5 计划选择脚本契约

四个独立实现共享同一契约（`.bat` 只转发同目录 `.ps1` 并透传退出码）：

- 调用：`select_plan.* [TARGET]`。argv 任一位置有 `-h` 或 `--help` 就向 stdout 打印含用法与退出码含义并 exit 0，不再看其他参数；否则最多一个 TARGET。未知选项/多余参数 exit 1、stdout 空；裸 `--` 也算未知选项。
- TARGET 省略（默认）：逐个读工作区 `docs/tickets/*/TICKET.md` 元数据第一个 `## ` 之前恰好一行的 `- 当前计划：`；`无` 跳过；否则须完整匹配本 ticket 的 `[PLAN-N](plan/PLAN-N.md)`，N 为正整数且无前导零，目标文件存在且不是目录。非法/缺失字段或文件即 exit 1、stdout 空、stderr 解释，不算成少一个候选。
- 默认候选比较 `HEAD` 树条目与工作区最终状态：HEAD 无该路径（含被忽略的新文件）即候选；否则比较类型、Unix 执行位、经 Git 内建 clean 转换后的普通文件 blob（符号链接比目标原始字节）。只有 index 不同、仅 mtime 不同或最终状态相同不算；不读 diff/status 路径列表。HEAD 普通文件在比较类型/执行位前，必须用 `git check-attr -z filter -- <P>` 的完整 info（包括空字符串）作为候选驱动名 n，只读查 `filter.<n>.clean`/`.process`；存在（含 `set`/`unset`/`unspecified` 或空名）或无法确认就 exit 1，不调用 `hash-object`。
- 恰好一个候选 → stdout 一行该计划仓库相对路径（POSIX 分隔）并 exit 0；零个 → exit 1、stdout 空、stderr 说明；多个 → exit 2、stdout 空、stderr 逐项列出并提示用 `/loop-review plan <ticket>` 指定。不按时间、编号代选。
- 显式 TARGET：安全 ticket 目录名 → 取该 ticket 当前计划；允许的 ticket/milestone 计划路径，`\` 规范为 `/`，拒绝越界/无效/不存在。显式选择不要求未提交，不受其他 ticket 影响；`路径`不要求是当前计划。
- 所有 Git 调用只读并设 `GIT_NO_LAZY_FETCH=1`；不写计划、工单、缓存、临时文件、`.git/index` 或新 Git 对象；不得调用 `git diff`、`git status`、`git ls-files` 作为选择步骤（它们可能刷新 index）。缺少实际操作要读的对象 → exit 1、stdout 空、有原因；不访问网络。错误统一 exit 1。
- 实现：Python 3 只用标准库（不导入 `ticket_core` 或第三方包，设 `sys.dont_write_bytecode=True`）；Node.js 8.17+；Bash 3.2+；Windows PowerShell 5.1 与 PowerShell 7+；`.bat` 是薄转发。README/SKILL 给出各平台调用例，Windows 直接运行 `.ps1` 时用 `-ExecutionPolicy Bypass`，当前环境没有的运行时如实标未验证。
- 测试：`tests/test_select_plan.py` 用标准库 unittest 在临时真实 Git 仓库对当前可用实现跑同一套用例，覆盖默认唯一/零/多候选、显式 ticket/path（含已提交）、非法输入/未知选项/帮助、当前计划缺失或删除、untracked/修改/仅 index/mtime、clean 过滤、执行位/符号链接、被忽略的新计划、外部 filter 驱动与空字符串驱动名不执行、部分克隆不懒取；并断言选择前后 `.git/index` 及仓库文件快照不变。缺运行时的实现可 skip 并汇报。

#### 1.6 文档与旧入口

- README 说明为何需要独立评审、复核和泛化到代码；两个入口与默认/显式选择；各脚本调用和退出含义；从固定输入到评审、复核、作者处置、修订重审、三轮上限和暂停；两种模式差异与边界。不能与 SKILL 矛盾或新增规则。
- 删除 `.agents/skills/plan-review-loop/SKILL.md` 和空目录，不保留兼容入口。根 README 只保留指向 `loop-review` 的新索引行；现行交付物（`loop-review/SKILL.md`、`loop-review/README.md`、根 README、`loop-review` 的脚本与 `scripts/AGENTS.md`）中不再有旧入口链接或旧触发词，旧技能目录不存在。历史计划、工单与评论的原文保留，不视为现行引用。
- `scripts/AGENTS.md` 只供维护者，按 1.1 的同步规则；SKILL 的计划模式不得引用、读取或依赖它。

## 实施步骤

1. 收到用户开始实现的明确指令后再动手，读取规则、工单和当前状态；不改变工单状态。
2. 新增技能文件、README、`scripts/AGENTS.md`、五个选择脚本入口和测试；删除旧技能并按 1.6 更新根 README。
3. 运行 `.venv/bin/python -m unittest discover -s .agents/skills/loop-review/tests -p 'test_select_plan.py' -v`（必要时加 `-B`/`PYTHONDONTWRITEBYTECODE=1`），以及 Node.js、Bash、PowerShell 中当前可用的实现；没有的运行时写明未验证。不把 skipped 当作全通过。
4. 运行 `.venv/bin/python .agents/skills/ticket/scripts/ticket.py check`，核对技能措辞、文件引用、旧入口删除、README 索引、脚本同步和只读性。每次 Git 诊断用 `--no-optional-locks`，仅作展示，不把它当对象判据。
5. 汇报实际文件、命令输出与未验证项；不自行暂存、提交或开始业务代码修改。

## 详细验收标准

- 文件齐全且措辞一致：SKILL、README、scripts/AGENTS、四个独立脚本+`.bat`、unittest；旧 `.agents/skills/plan-review-loop/` 已删除，现行交付物（`loop-review/SKILL.md`、`loop-review/README.md`、根 README、`loop-review` 的脚本与 `scripts/AGENTS.md`）没有旧入口链接或旧触发词（历史计划、工单与评论的原文保留，不算现行引用）；根 README 索引为 loop-review；SKILL 不引用 scripts/AGENTS。
- `/loop-review plan` 与 `/loop-review code` 两模式，公共规则含 1.2 的三轮上限、仅阻断/重要阻塞、评审通过才复核、后轮聚焦修订与回归、作者逐条处置；默认 plan 只选一个未提交的 ticket 当前计划，0/多候选/错误退出且不启动评审；显式 ticket/路径不看未提交；code 不设 PR 或范围。
- 选择脚本完全实现 1.5：TARGET/帮助/退出码/stdout/stderr、当前计划校验、HEAD-工作区最终状态比较、特殊 filter 的只读拒绝（含空字符串）、不懒取、不写仓库；四实现行为一致，`.bat` 只转发。测试覆盖 1.5 的用例并对可用实现全通过，缺运行时的 skip 如实报告。
- 代码模式的对象与 `W` 按 1.4：包含 HEAD 追踪与工作区实际存在路径的类型/执行位/完整内容/删除；不含 index-only 幽灵；不使用 diff/status 作判据；每轮重算一致才有效；外部 filter/部分克隆不写不取；默认只读、改代码需明确指令、不自动 Git 状态操作。
- 代码/技能不绑定具体 agent/模型；作者不用改别人的评审结论、不冒充独立评审；作者能按证据部分采纳/不采纳。
- `ticket.py check` 通过；实施后只改上述授权文件与工单产物，`ticket_core.py` 既有修复保留且不新增改动；没有自动暂存或提交。

## 风险与恢复方式

- 选择脚本用 `git diff`/`status`/`ls-files` 或 mtime 触发误判、写 index → 按 1.4/1.5 用 HEAD 树与工作区直接比较、只读对象操作；测试断言 index 与文件快照不变。
- 外部 clean/process filter 或空字符串驱动名执行写操作 → 查完整 `<info>`，含空字符串及 set/unset/unspecified；存在即拒绝；sentinel 测试证明没执行。
- 部分克隆懒取或写对象 → 全部 Git 调用设 `GIT_NO_LAZY_FETCH=1`，缺实际要读对象即停；不访问网络。
- 多语言实现漂移或旧入口残存 → `scripts/AGENTS.md` 的同步约定、共享测试、全仓搜索旧名与根 README 索引核对。
- 评审无限循环、低价值细节引发轮次膨胀 → 执行 1.2 的默认三轮上限、严重度门槛、评审通过才复核、后轮聚焦与前轮发现处置；三轮未过停下汇报，不自动续。
- 计划或报告写错事实、重复快照 → 只从当前命令与文件取事实；对可变状态不并列抄写多处；提交前先做 `ticket check` 与文件/命令校验。
- 需求变更或用户暂停 → 立即停派新代理，按 1.2 第 7 条处理；不把旧评审结论当成新版本的结论。

## 待确认事项

- 计划内容无待确认；评审通过不等于批准执行或提交。
- 用户已同意以本版作为收口版，并接受默认最多三轮、仅阻断/重要问题阻塞、减少重复验证的规则。本轮若开始评审，从 PLAN-13 重新按最多三轮执行；此前九轮历史不追补。
- 是否有 Windows、PowerShell 等运行时以实施时环境为准；没有则如实报告未实机验证，并在文档中给出调用方式。
