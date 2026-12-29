# PLAN-12 循环评审技能支持计划与代码

- 制定时间：2026-12-30T02:09:33+08:00
- Git 基线：feature/vzs-36-loop-review@bbca71（tree dd7764）
- 工作区：未提交修改 16 项（HEAD tree 不包含）
- 替代计划：[PLAN-11](PLAN-11.md)

## 目标与依据

**本次相对上一版的修订（PLAN-12 相对 PLAN-11）**

第 8 轮评审与复核对 PLAN-11 的结论均为“需修订”。作者逐条核实评审与复核意见并自行复验后，本版作以下修订：

- **F8-1 采纳（重要）**：改正摘要、步骤 13 的验证条目、步骤 14、验收 12、相关风险和全文对应快照：index 原有 15 项不含 PLAN-11；`docs/tickets/README.md` 为 `MM`、`docs/tickets/VZS-36/TICKET.md` 为 `AM`（index 仍 PLAN-10 旧版），`docs/tickets/VZS-36/plan/PLAN-11.md` 是未追踪 `??`，旧技能在工作区仍有 67 行，故不是 `AD`。补充提交前须由用户明确决定暂存 PLAN-11/PLAN-12、最新 TICKET、最新工单列表，清理旧技能 index 条目并保留已暂存的 `ticket_core.py` 修复。
- **F8-2 采纳（次要）**：1.5 明确把完整 `<info>`（包括空字符串）当作候选驱动名 n；空字符串时查询 `git config --get filter..clean` 与 `git config --get filter..process`，有配置或无法确认就 exit 1、不执行 hash-object。测试、验收 16/21 加入 `* filter=` 配 `[filter ""]` clean/process 的 sentinel 用例；其余相关表述补“含空字符串”。作者在临时仓库复验：`git check-attr -z filter -- f` 返回空 info、`git config --get filter..clean` 返回 0，`GIT_NO_LAZY_FETCH=1 git hash-object --path=f -- f` 执行了写 sentinel 的命令。
- **A8-1 采纳（复核新增次要）**：一并改正顶部“工作区”计数与步骤 13 验证条目中同类过时快照。ticket CLI 在写入前采样顶部的“工作区”元数据，本版为 16 项（15 个已进入 index 的路径，加上未追踪的 PLAN-11；不含随后新增的未追踪 PLAN-12），不能表述为“15 项”或“工作区与 index 一致”；正文说明这个口径。
- 复核确认 F8-1、F8-2 成立并提出 A8-1；上述均已采纳并纳入本版。其余方案沿用 PLAN-11。

执行前置与当前快照：用户于 2026-12-30 01:47 明确允许修复现有工单校验的计划编号排序缺陷（用于提交 PLAN-10）。`.agents/skills/ticket_core.py` 的 `_validate_ticket` 原先把 `plan/` 文件名字典序得到的编号与 `1..max` 比较，已有 `PLAN-1..9` 时新增 `PLAN-10` 会被误报“计划编号必须从 PLAN-1 起连续递增”；本版提交前只把该编号列表按整数排序再比较连续性，不改其他 CLI 行为。这是用户授权的现场修复，不属于 `loop-review` 功能，也不改变本计划其余范围。

第 8 轮评审与复核针对 PLAN-11 时的真实快照：`git --no-optional-locks status --short --untracked-files=all` 共 16 个不同路径——index 中的 15 项是 `A .agents/skills/plan-review-loop/SKILL.md`、`M .agents/skills/ticket_core.py`、`M README.md`、`M docs/tickets/README.md`、`A docs/tickets/VZS-36/TICKET.md`、`A docs/tickets/VZS-36/plan/PLAN-1.md` 至 `PLAN-10.md`；工作区另有未追踪的 `?? docs/tickets/VZS-36/plan/PLAN-11.md`。工作区与 index 并不一致：`docs/tickets/README.md` 为 `MM`，`docs/tickets/VZS-36/TICKET.md` 为 `AM`（两者的 index 都是 PLAN-10 旧版，工作区已指向 PLAN-11）；旧技能文件仍在工作区（67 行），所以是 `A ` 而不是 `AD`；index 中没有 PLAN-11，也没有 `A .../PLAN-11.md`。本文件顶部的“工作区”元数据由 ticket CLI 在写入本版前采样，计 16 项，对应上述含未追踪 PLAN-11 的状态；PLAN-12.md 在写入后才出现，不在该计数里，写入后 `git status` 会有 17 个路径（另有未追踪的 PLAN-12）。计划只通过 ticket CLI 更新工单和计划，不执行 `git add` 或任何 index 操作。

现有 `.agents/skills/plan-review-loop/SKILL.md` 只针对工单或里程碑计划：每版由一名全新、独立、只读的评审代理评审，再由另一名全新、独立、只读的评审代理复核，作者按证据处置、修订后重审，直到同一版双通过。用户要求同一套循环评审也能用于代码 review，并指明入口：`/loop-review plan` 循环审核计划，`/loop-review code` 循环审核当前修改的代码。用户随后补充默认计划入口：不带目标的 `/loop-review plan` 审核未提交的最新 plan，未提交的 plan 只在一个 ticket 时继续，有多个 ticket 就退出，除非指定评哪个 ticket 的 plan；又要求新增专门判断要评审哪份 plan 的脚本、把 loop-review 作为不绑定具体 agent 的通用 skill，并给新技能配说明用法、流程、背景及原因的 README。之后又要求扩大多语言选择脚本并彻底删除 `plan-review-loop`。最新要求还要在技能脚本目录放一份 `AGENTS.md`，约定所有 `select_plan.*` 实现同步修改；用户明确 `SKILL.md` 不引用或使用 `scripts/AGENTS.md`。本计划把这项能力写成新的通用技能 `loop-review`，不保留旧入口。

已定口径：

- `/loop-review plan` 只评审一份计划版本；不带目标时只选未提交的 ticket 最新计划，候选 ticket 为 0 个或多个时退出不评，显式指定 ticket 或计划路径才选该目标。`/loop-review code` 只评审当前工作区相对 HEAD 的未提交代码改动。计划目标统一由同一行为契约的多语言选择脚本判定。
- 计划默认选择只覆盖 ticket：最新 plan 是该 ticket `TICKET.md` 的 `当前计划` 所指版本；未提交是工作区当前内容相对 HEAD 新增或修改。同 ticket 有多个旧 PLAN 未提交也不改选旧版；里程碑计划不参与默认选择，须显式给出计划路径。
- 显式 `/loop-review plan <ticket>` 取该 ticket 的当前计划；显式计划路径取该份计划。显式指定不看其他 ticket，也不要求目标未提交；没有有效当前计划或路径不存在就说明并退出，不自动新建或另选。
- 一次循环只评一个对象。用户同时要求计划和代码时分开评审、各自固定输入和结论。
- 两种模式共用：每轮由一名全新、独立、只读的评审代理评审，再由另一名同类评审代理复核；作者逐条核实并处置；同一版双通过才结束。具体用哪个 agent、模型或工具由执行环境提供，技能不固定。
- 代码模式默认只读；只有用户明确要求修改时才改代码；不自动暂存、提交、推送、合并，也不改工单状态。
- `loop-review` 自带面向使用者的 `README.md`，说清背景及原因、用法、流程、两种模式差异、各个选择脚本入口与边界；`SKILL.md` 是代理执行规则，两者不矛盾，README 不逐条复制规则正文。
- 不保留 `plan-review-loop`：删除旧技能文件与空目录，实际对外只有 `loop-review` 一个技能入口；根 README 和交付文档只索引它。
- 选择脚本目录自带 `AGENTS.md` 维护约定：修改任一 `select_plan.*`（包括行为等价的重构、注释或格式改动），或选择契约、测试、README 的脚本用法时，都须在同一次改动中检查并同步四份独立实现、`.bat` 入口、测试、`SKILL.md` 与 `README.md`；不得以“未改变输出”或“仅文档修改”为由只改一处。新增或删除实现也更新清单；不能只改一种语言或留下旧规则。它放在 `scripts/` 下，方便后续更新技能脚本时直接找到；它是给维护脚本者的约定，`SKILL.md` 不引用、不读取、不依赖它。

`loop-review` 是跨宿主、跨代理的通用技能说明，不绑定 DSH 或任何具体 agent、模型、供应商或创建独立评审的工具名。调用约定写成：从用户原始消息中 `/loop-review` 后的第一个词读取 `plan` 或 `code`，不依赖任何宿主特有的参数替换占位符；`plan` 后可以跟一个显式目标：ticket 编号（如 `VZS-36`）、计划路径，或用自然语言明确说出的同一目标；`code` 不带范围目标。没有模式、模式不是这两个词或目标无法唯一确定时先询问，不猜测；不带目标的 `plan` 走 1.3 的默认选择规则。

## 详细方案

### 1. 新增 `.agents/skills/loop-review/` 技能包

#### 1.1 元数据与结构

- frontmatter：`name: loop-review`；`description` 写明这是对计划或当前未提交代码改动执行的评审循环，每版由全新、独立、只读的评审代理独立评审、另一名全新、独立、只读的评审代理复核，按证据处置修订直到同一版通过，代码模式默认只读、只有明确要求才修改。
- 正文结构：`# loop-review` → 调用与模式 → 公共规则 → 计划模式（内含标题为 `### 1.5 计划选择脚本` 的小节，承载本计划 1.5 的共同行为契约）→ 代码模式。`SKILL.md` 不引用、不读取、不依赖 `scripts/AGENTS.md`。
- 目录结构：`.agents/skills/loop-review/SKILL.md`、`README.md`、`scripts/AGENTS.md`、五份 `scripts/select_plan.*` 与 `tests/test_select_plan.py`；`scripts/AGENTS.md` 是脚本维护约定，不是面向使用者的文档。
- 「调用与模式」写明：`/loop-review plan` 进入计划模式，不带目标时按 1.3 默认选择，带 ticket 编号或计划路径时显式指定；`/loop-review code` 进入代码模式，不接收评审范围目标。`plan` 与 `code` 以调用消息中的原词为准，不依赖内容被改写的占位符；无模式、未知模式或目标不明确时先问，不默认评审。并说明技能不绑定具体 agent、模型或宿主工具，独立评审用当前环境可提供的合适代理机制。

#### 1.2 公共规则（两种模式一致）

- 角色：评审员与复核员是两个不同角色、互不兼任，各由一名全新、独立、只读的评审代理承担。每轮都要新开与角色相称的独立上下文：不复用前轮成员，不共享作者本轮的推理或前轮评审意见；不得用作者自评或同一上下文里的角色扮演代替独立评审。技能不限定由哪一个 agent、模型、厂商或工具来执行，由当前环境按这些条件选用可用的独立评审机制；环境不能提供独立于作者的评审执行者时停下说明。作者是调用本技能的代理，负责核实发现、处置与修订。
- 只读含义：可读文件、运行只读命令；不改被审文件、不写仓库或其他系统状态、不暂存、不提交、不推送、不调用写操作。临时文件只可放系统临时目录并清理；会写仓库缓存、测试产物或数据库的测试不在原工作区运行，改为报告未验证。评审期间作者不得改动被审对象。
- 提示词自包含：只给本轮输入与评审要求，不预置结论、不暗示问题数量，也不附历史评审意见或作者倾向；复核员只拿到同一版输入与本轮评审员的完整意见，不给作者的解释。
- 独立评审：评审员返回 `总体结论：通过 | 需修订`；发现用 `F<轮>-<序号>` 编号，逐条写级别（阻断/重要/次要）、位置、问题、要求怎么改和依据，并给出已核对范围与未验证项；无发现也给出结论、范围与未验证项。有阻断或重要发现时为「需修订」；次要发现可列出，由作者决定是否本轮处理。
- 独立复核：即使首评无发现，也另由一名全新、独立、只读的评审代理复核。复核员逐条判定每项评审发现成立 / 部分成立 / 不成立并附依据，核对严重度与改法，抽查评审员声称已核对的事实，查是否漏掉阻断或重要问题。复核员自己的新发现用 `A<轮>-<序号>` 编号，级别、位置、问题、要求怎么改、依据等其余格式同评审发现。复核返回 `复核结论：通过 | 需修订`、逐条判定与依据、新发现、已核对范围与未验证项。
- 作者处置：逐条读取证据并自行核对（必要时跑只读命令），标为采纳 / 部分采纳 / 不采纳；不采纳须有规则或源码依据，不能只凭偏好驳回。评审与复核结论不一致，或双方留下未决事项时，不当作通过；先核实，若仍需修改就按下一项处理；核实后无需修改也不以作者判断代替双通过：记录双方结论、依据与未决点并暂停交用户决定。成立且需要修改的发现应修订；只由次要问题引起的改动也按修订处理。次要发现是否本轮处理由作者决定；决定处理的成立发现属于需要修改，决定不处理的在处置记录写明理由。
- 修订：只有已有用户授权修改时才实施（计划模式为按规则可写计划；代码模式须用户明确要求修改）。修订后的内容是新版本，按该模式规定形成固定版本，由两名全新独立评审代理重新评审与复核。同一版没有修改就不升级，也不为新版沿用旧版的「通过」。未获授权修订时停在处置记录并等用户指令，不以修订代替只读边界。
- 结束与阻塞：成功 = 同一版评审、复核均为「通过」，作者确认没有未处理的阻断或重要问题，并记录每条发现的处置；汇报版本、轮数、每轮结论、实质修订与未验证项。暂停 = 需要用户决策、证据不足或无法核对、当前环境无法提供独立评审代理、用户要求停止或连续两轮未通过且没有实质进展；写明阻塞点，不声称通过，用户未明确要求时不自行恢复。轮数按一组评审加复核计；用户指定最少轮数时，达到前即使同一版双通过也继续：不升版，另由两名全新独立评审代理重评同一版；未指定时不凑轮数，也不跳过任何一方。

#### 1.3 计划模式

入口为 `/loop-review plan`。沿用原计划评审循环的边界与流程，不保留旧技能入口。`SKILL.md` 的计划模式开头先设标题为 `### 1.5 计划选择脚本` 的小节，写入本计划 1.5 的共同行为契约（TICKET 解析、TARGET 与帮助、默认候选、退出码与输出、只读限制）；不写只供维护者看的 1.7 约定或测试文件实现细节，也不引用 `scripts/AGENTS.md`。随后正文要求目标选择按该小节的共同契约，由当前环境可用的多语言选择脚本判定：一开始就用当前环境可用的实现运行（Python、Node.js、Bash、PowerShell 或 Windows `.bat`），给同一套参数；成功只采用 stdout 的唯一路径，非零退出就停下并向用户转告 stderr 的说明或候选列表，不另写一套启发式，也不调用评审代理。

- **默认选择（`plan` 后没有目标）**：
  - 只看当前工作区的 ticket 计划。脚本枚举 `docs/tickets/*/TICKET.md`，读工作区版本的 `- 当前计划：` 链接，取同 ticket 的 `plan/PLAN-<n>.md` 作为该 ticket 的最新计划。`当前计划：无` 跳过；TICKET 元数据缺失或格式错误、链接不指向本 ticket 的合法计划、目标文件不存在时报错退出，不算成 0 个候选，不静默跳过也不按目录编号最大补选。
   - 「未提交」按工作区最终状态直接与 `HEAD` 树中同一路径比较，不读 index、不看路径是否出现在 diff 列表。先校验当前计划文件存在且不是目录；它在 `HEAD` 中无条目（新文件，不论是否被忽略）→ 该 ticket 是候选。有 `HEAD` 条目时：条目为普通文件（`100644`/`100755`）→ 不论工作区最终类型或执行位，先按 1.5 只读检查该路径的 `filter` 属性与有效配置：把 `git check-attr -z filter -- <P>` 返回的完整 info（包括空字符串）作为候选驱动名 n，查询该名字是否存在 `clean` 或 `process` 驱动配置；存在（包括 n 字面为 `set`、`unset`、`unspecified` 的命名驱动，或 n 为空字符串）或无法确认、查询失败就 exit 1、stdout 空、stderr 给原因，不执行 hash-object。确认该 n 没有有效驱动后：工作区不是普通文件即候选；是普通文件则以自身 `lstat` 的任一执行位与 `100755` 对应，执行位不同即候选；同为普通且执行位一致时，用不带 `-w` 的 `git hash-object --path=<P> -- <P>` 对工作区文件按 Git 内建 clean 过滤（text/eol、working-tree-encoding 等，含换行归一）后的 blob 对象 ID 与 `HEAD` 条目的对象 ID 比较，不等即候选。所有 Git 调用设 `GIT_NO_LAZY_FETCH=1`；读取当前操作实际所需对象失败时（如 HEAD commit/tree 缺失、`cat-file` 要读的符号链接目标 blob 缺失）同样 exit 1、stdout 空、stderr 给原因，不触发懒取；仅缺未被读取的 HEAD 普通文件 blob 不要求失败。`HEAD` 条目为符号链接（`120000`）→ 工作区须为符号链接，用 `git cat-file blob <HEAD 对象 ID>` 的原始链接目标字节与工作区 `readlink` 的原始字节比较，不等即候选；类型不同同样候选。`HEAD` 缺失无法解析或条目是 gitlink 等不支持类型 → exit 1、stdout 空、stderr 给原因。仅 index 与 `HEAD` 不同（暂存修改或暂存删除后写回同字节）、仅 mtime/stat 不同，而工作区最终类型、执行位与过滤后 blob 都与 `HEAD` 相同的，不算候选。工作区没有 Unix 执行位语义的平台（如 Windows）不比较执行位；内容/类型仍按上述比较。当前计划文件在工作区缺失或已删除时，按上一条对目标文件不存在报错：exit 1、stdout 空、stderr 给原因，不进入候选计数，也不当成候选少一个。
  - 选择单位是 ticket：对每个有未提交当前计划的 ticket 只取它当前的那一份，同 ticket 其他旧 PLAN 即使也未提交也不参与计数或挑选。候选 ticket 恰好 1 个 → 评它的当前计划。候选 ticket 0 个 → 不启动评审，说明没有未提交的 ticket 当前计划并结束，不改评已提交计划或旧版。候选 ticket 2 个及以上 → 不启动评审，逐个列出 ticket 与当前计划路径，说明对象不唯一，并提示用 `/loop-review plan <ticket>` 指定后结束；不得按修改时间、编号或印象代选。
  - 默认自动选择只覆盖 ticket 计划；里程碑计划不参与默认候选，须显式给出计划路径。
- **显式指定目标**：`/loop-review plan <ticket>`（如 `/loop-review plan VZS-36`）只取该 ticket 的当前计划；`/loop-review plan <计划路径>` 只取该路径的计划，可指向 ticket 或里程碑计划（须是仓库中 `.../plan/PLAN-<n>.md` 且文件存在）。用户用自然语言明确说出的 ticket 或计划路径同样算显式指定。显式指定不走默认候选规则：不再看其他 ticket，也不要求所指定计划未提交，直接评指定版本并在输入中如实注明是否未提交。ticket 不存在、无当前计划或路径无效时说明并结束，不自动新建或另选。有效输入但另有未提交计划的其他 ticket 不影响显式目标。
- 计划与代码同时被要求时分别得出结论，不混成一次评审。
- 停在计划阶段：只有调用本技能的作者代理可在获授权时通过 ticket 或 milestone CLI 写入新计划及自动维护的元数据；其余仓库操作只读。不改源码、工单状态或目标版本，不写应用数据库或外部系统，不开始实现，不提交。评审通过不等于批准执行，须另等明确开始指令。
- 开始前读约束索引、工单或里程碑、当前计划及相关源码。影响范围或验收的未定决策先问用户；未答写进计划「待确认事项」，不代选。选中当前计划后就直接评审该版，不为启动评审另起一版；没有计划且用户授权起草时，加载 ticket 或 milestone skill，经对应 CLI 写入 `PLAN-N` 并跑 `check`；不手改计划头、当前计划链接或评论。
- 固定每轮输入：任务目标、计划路径、关联工单或里程碑、适用约束、Git 基线与工作区实际情况。默认选择时记下脚本返回的当前计划路径（按 1.5 的候选规则它是唯一候选 ticket 的当前计划）；显式指定时记下用户原话中的目标。工作区有未提交改动就如实写明，不当作已提交基线。
- 评审覆盖：对照工单目标核对范围、步骤、验收、风险与恢复；核对计划声称的路径、符号、行号与行为是否与当前源码一致；找漏掉的约束或失败路径、不可验证的验收、自相矛盾、过度设计，以及与关联计划或仓库规则冲突的要求；分清已核对与无法核对或未验证。
- 修订用 ticket 或 milestone skill 新增下一号计划（`ticket.py plan` / `milestone.py plan`，六节正文），保留旧版；新版开头写「本次相对上一版的修订」：采纳的发现编号与对应改动，部分采纳、不采纳的写明理由与依据；只有关联计划确实受影响时才修订它。写完跑对应 `check`。
- 结束汇报当前计划路径、轮数、每轮结论、实质修订与未验证项，并明确仍在等待开始指令。

#### 1.4 代码模式

入口为 `/loop-review code`。

**评审对象。** 当前工作区相对 HEAD 的全部未提交改动，仅此一种，不设范围。对象由 HEAD 树与工作区最终状态定义，不由 index、暂存区或 Git 状态文本定义：

- 差异清单逐路径比较 HEAD 树与工作区实际状态得到：HEAD 有而工作区缺失为删除；HEAD 无条目而工作区有（无论是否暂存）为新增，逐个给完整内容；两侧都有但类型不同、在有 Unix 执行位语义的平台上的普通文件执行位不同，或原始字节内容不同则为修改；都一致就不是差异。符号链接比较链接目标原始字节。HEAD 用 `git ls-tree -r -z --full-tree HEAD` 读取，工作区路径、类型与内容按下面 `W` 的 `P` 与 `lstat`。不得把 `git diff HEAD`、`git status` 的输出当作对象或差异判据；例如 `git rm --cached` 后写回相同内容，不得显示成删除或新增。
- 上述新增文件逐个给完整内容，不能只列路径。被忽略且未进入索引的未追踪文件不属于代码对象。
- 已提交的历史、其他分支、PR 都不属于对象。暂存区只是可选的状态元数据，不另作对象或差异依据：评审看工作区最终内容，暂存区里可能是旧快照。
- 工作区有无关改动或范围外文件时不能自行缩小 `W` 或对象，只能在评审中指出；要拆分评审须由用户先整理工作区。

**开始前。**

1. 在仓库根目录确认当前 `HEAD`（并取完整 tree ID），读取 `.agents/docs/rules/AGENTS.md` 及改动涉及子目录的 AGENTS.md；有关联工单或计划就一并读取，作为上下文。所有读 Git 对象的调用统一设 `GIT_NO_LAZY_FETCH=1`；若部分克隆/promisor 缺所需对象，停止并报告无法只读固定版本，不触发懒取。
2. 固定本轮输入：用户请求（含是否明确要求修改代码）、关联工单/计划与验收、适用约束、HEAD 的完整提交 ID 与 tree ID、版本标识、按本节定义由 HEAD 树与工作区逐路径比较得到的差异清单（新增给工作区完整内容；修改给 HEAD blob 与工作区完整内容；删除给 HEAD blob 完整内容）、作者声称已跑的验证命令与结果（如有）。不调用 `git status` 或 `git diff` 构成输入：两者都不是对象判据，且都会执行外部 clean filter 并可能在旧 stat 下刷新 `.git/index`。如确需给人看 unified diff，只用系统临时目录中的 HEAD blob 与工作区文件副本运行 `git diff --no-index` 并清理，结果仅展示，不参与固定输入、版本或结论依据；如确需暂存状态说明，只从 `git ls-files --cached` 与 HEAD 的只读枚举推导元数据，明确它不属于固定输入或 `W`。作者的声称不是独立验证。
3. 版本标识写 `HEAD=<完整提交 ID>（tree <完整 tree ID>）; W=<完整 SHA-256 十六进制摘要>`。按下面算法算 `W`：

   - 设 `P` 为 HEAD 树全部路径（来自 `git ls-tree -r -z --full-tree HEAD`）与 `git ls-files -z --cached --others --exclude-standard` 输出中在工作区 `lstat` 实际存在的路径之并集（均以 NUL 分隔）；去重后按路径原始字节的无符号升序排序。`exclude-standard` 让未追踪新文件遵循仓库忽略规则；只存在于 index 而工作区缺失的路径（如 AD ghost）不并入 P。
   - 取 `HEAD` 的完整 commit ID 与 `HEAD^{tree}` 的完整 tree ID，构造字节串 `B`：先写 ASCII `loop-review-v1\nHEAD <commit>\nTREE <tree>\n`，再按 `P` 的顺序逐个追加记录。
   - 每个路径 `p` 先写成字节序列 `p`（原样，不改换行或编码）。按不跟随符号链接的文件状态（`lstat`）取项：普通文件记 `F`，`data` 为完整原始字节，执行位取自身 `lstat` 的权限位，任一执行位（`0o111`）存在记 `x`，否则记 `-`；符号链接记 `L`，`data` 为链接目标的原始字节，执行位固定记 `-`，不取链接自身或目标；路径不存在（含工作区已删除）记 `M`，`data` 为空，执行位固定记 `-`，不保留 HEAD 或 index 的原有模式位。把 `TYPE`、`p` 的字节长度、`data` 的字节长度、执行位按 ASCII 十进制写成 `<TYPE> <len(p)> <len(data)> <x|->\n`，接着写 `p` 原字节、一个 NUL、`data` 原字节、一个 NUL。所有长度是字节数。规范记录示例：原为 `100755` 的 tracked 文件 `a` 被工作区删除时记 `M 1 0 -\n`，随后字节为 `a\0\0`；符号链接 `link` → `target` 记 `L 4 6 -\n`，随后字节为 `link\0target\0`。遇到目录、gitlink 或其他特殊类型就暂停，不猜编码（本仓当前无 submodule）。
   - `W` = 上述整个 `B` 的小写十六进制 SHA-256。相同字节只产生相同 `W`；被审内容或 HEAD 有变化就产生新 `W`。实现和评审都不能用未固定的 diff 展示格式来计算 `W`。

   每轮输入和汇报都带完整版本标识。评审员与复核员必须各自按同一算法从当前工作区独立重算 `W`，并在开始和结束时各比较一次；与收到的版本不一致就停止并报告「版本已变」，不评审混合版本，结论无效。作者按新内容重新固定版本并换两名全新独立评审代理重审。

4. 评审期间作者不得修改被审文件。评审员可读当前工作树中的完整源码；只要重算的 `W` 仍一致，内容就由该版本固定。任何 HEAD、工作区路径集合、类型、执行位或内容变化都是新版本，必须重新固定输入并换两名全新独立评审代理。

**评审覆盖。** 对照用户请求、关联工单或计划和验收，核对改动是否实现预期、有无遗漏或范围外改动；检查正确性、边界与失败路径、回归、数据丢失或安全风险、资源清理、兼容性；读改动周围的完整源码；检查测试是否覆盖新行为与失败路径、断言是否有效、文档是否随行为更新；找过度设计、与仓库规则冲突处。位置写 `文件:行` 或 diff hunk 并附源码或 diff 依据；分清已核对与未验证。

**写权限。**

- 默认只读：用户只要求评审时，作者只处置与汇报，不改代码；有待修订发现就停在待处理并说明，等用户明确指令。
- 用户明确要求「修到通过 / 改完再审」时，作者按证据采纳、部分采纳或不采纳，只改与发现相关、本次被审改动或关联工单范围内的代码、测试及随行为更新所需的文档，并跑相关验证；不得为消除发现删断言、跳过测试或降低验收；写明相对上一版改了什么、采纳了哪些编号与不采纳的依据。改完重新计算 `W` 形成新版本，回到两名全新独立评审代理重审的完整循环。需要超出范围或产品取舍时暂停问用户。
- 无论是否获授权修改：不自动 `git add`、`git commit`、`git push`、改分支或历史、改工单状态；提交、合并、发布另需用户明确指令并遵守仓库规则。评审通过不等于批准暂存、提交、推送、合并或发布。若用户另行授权提交而使 HEAD 改变，按新 HEAD 重新固定版本，不能沿用旧通过。
- 结束汇报版本标识、改动文件、轮数、每轮结论、发现处置、已跑验证与未验证项，并说明通过不等于批准提交或合并；如果暂存区仍是被审工作区之外的旧内容，也要明确提示。

#### 1.5 计划选择脚本（多语言实现）

`scripts/` 下提供同一行为契约的五个可运行入口：四份独立实现与一个 Windows `.bat` 转发入口，专门决定 `/loop-review plan` 本次评审哪份 plan。它们不评审计划、不创建或调用评审代理、不改计划或工单、不写文件、缓存或临时文件；所有 Git 调用都设 `GIT_NO_LAZY_FETCH=1`，部分克隆/promisor 缺少实际读取的对象时直接失败，不懒取也不写 `.git`（仅缺未被读取的 HEAD 普通文件 blob 不要求失败）。默认候选只用 `git ls-tree`、`git cat-file`、`git check-attr`、只读 `git config` 与不带 `-w` 的 `git hash-object` 等只读 plumbing 直接比较 HEAD 树（不得调用会刷新 index 的 `git diff`/`git status`/`git ls-files`，也不以 `GIT_OPTIONAL_LOCKS=0` 作为只读保证）；调用 `hash-object` 前必须按 1.5 用 `git check-attr -z filter -- <P>` 的完整 info 作候选名（包括空字符串），查有效 `filter.<n>.clean`/`.process` 配置；存在或无法确认就拒绝，不能只凭属性字面值判断。按退出码判错；所有实现都不使用第三方依赖。入口与调用方式（后续维护约定见 1.7）：

- `scripts/select_plan.py`：Python 3 独立实现（仓库的 macOS/Linux 环境用 `.venv/bin/python`，Windows 用 `.venv\Scripts\python.exe` 或 `python`）。只用 Python 标准库独立读取 TICKET 元数据并解析当前计划，不导入 `ticket_core` 或任何第三方包；入口设 `sys.dont_write_bytecode = True`，避免生成或更新 `__pycache__`。
- `scripts/select_plan.js`：Node.js 18+ 实现，只用标准库，不写缓存。
- `scripts/select_plan.sh`：Bash 实现，`#!/usr/bin/env bash`，兼容 macOS Bash 3.2 及 Linux/Git Bash；只用 Bash 内置、Git 与常见文本工具，不用 Bash 4+ 专有特性。
- `scripts/select_plan.ps1`：PowerShell 实现，兼容 Windows 上的 Windows PowerShell 5.1 以及 Windows/macOS/Linux 上的 PowerShell 7+；不依赖外部模块；源文件用 UTF-8 BOM 让 5.1 正确解析，入口把 `[Console]::OutputEncoding` 与 `$OutputEncoding` 设为 UTF-8，输出按 UTF-8 编码；测试驱动按 UTF-8 解码 stdout/stderr。
- `scripts/select_plan.bat`：Windows 薄入口，用 `%~dp0` 找同目录的 `select_plan.ps1` 并以 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File ... %*` 转发全部参数，`exit /b` 原样返回退出码；没有自己的候选逻辑，找不到 PowerShell 就明确报错（exit 1）。

Python、Node.js、Bash、PowerShell 四份是独立实现，不互相调用；`.bat` 只调用 Windows 自带的 PowerShell。在仓库根目录使用当前环境可用的一个入口（TARGET 可省），各入口必须得到相同判定。

macOS / Linux：

```
.venv/bin/python .agents/skills/loop-review/scripts/select_plan.py [TARGET]
node .agents/skills/loop-review/scripts/select_plan.js [TARGET]
bash .agents/skills/loop-review/scripts/select_plan.sh [TARGET]
pwsh -NoProfile -File .agents/skills/loop-review/scripts/select_plan.ps1 [TARGET]
```

Windows（直接运行 `.ps1` 时显式加执行策略，或改用 `.bat`）：

```
.venv\Scripts\python.exe .agents\skills\loop-review\scripts\select_plan.py [TARGET]
python .agents\skills\loop-review\scripts\select_plan.py [TARGET]
node .agents\skills\loop-review\scripts\select_plan.js [TARGET]
bash .agents\skills\loop-review\scripts\select_plan.sh [TARGET]
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .agents\skills\loop-review\scripts\select_plan.ps1 [TARGET]
pwsh -NoProfile -ExecutionPolicy Bypass -File .agents\skills\loop-review\scripts\select_plan.ps1 [TARGET]
.agents\skills\loop-review\scripts\select_plan.bat [TARGET]
```

Windows 默认的 PowerShell 执行策略可能拦截 `.ps1`；这时用带 `-ExecutionPolicy Bypass` 的显式调用或直接调用 `.bat`。本机没有 Windows 或 PowerShell；实施时若仍没有对应环境，只做静态核对并报告未实机验证。

共同行为契约：

- **TICKET 读取**：读 `docs/tickets/<ticket>/TICKET.md` 的工作区最终内容（UTF-8）。只取首个 `\n## ` 之前的元数据区；必须恰好有一行匹配 `^- 当前计划：(.*)$`（半角冒号），值去掉首尾空白。值为 `无` → 跳过；否则必须完整匹配 `\[PLAN-([1-9]\d*)\]\(plan/PLAN-\1\.md\)` 才能读出编号，且 `docs/tickets/<ticket>/plan/PLAN-<n>.md` 必须存在且不是目录。重复/缺失字段、格式不符、链接不是本 ticket 的合法计划、目标文件在工作区缺失或已删除，都是错误（exit 1），不静默当候选少一个，也不按最大编号补选。四份实现按这段同一规则各自解析，用同一套测试对照输出。
- **TARGET 与帮助**：`-h` / `--help` 的优先级最高：argv 任一位置出现完整等于 `-h` 或 `--help` 的参数，就向 stdout 打印含可选 TARGET 与退出码含义的用法并 exit 0，不再检查其余参数，也不读仓库。没有这两种参数时，最多一个位置参数 TARGET；无 TARGET 即默认选择。任何以 `-` 开头的参数（包括裸 `--` 与 `-- VZS-36` 中的 `--`）除 `-h`/`--help` 外都是未知选项，不把 `--` 当作选项终止符；未知选项、多余参数（包括第二个 TARGET）都是用法错误：exit 1、stdout 空、stderr 说明。帮助文本不要求各实现逐字相同。
- **默认选择（无 TARGET）**：枚举 `docs/tickets/*/TICKET.md`，按上条逐 ticket 读取当前计划；TICKET 或当前计划无效、目标文件在工作区缺失或已删除即 exit 1，不进入候选统计。`当前计划：无` 跳过。一个 ticket 是候选，当且仅当它当前计划已在工作区验证有效且工作区最终状态与 HEAD 树中该路径的条目不同。比较只读 HEAD 对象，不读 index，不以“路径出现在某个 diff 列表”为判据；不得调用 `git diff`、`git status`、`git ls-files` 等可能刷新 index 的命令。按当前计划路径 P：① `git ls-tree -z HEAD -- <P>` 无条目（新文件，含被忽略的未追踪文件）→ 候选；HEAD 无法解析或条目为 gitlink 等不支持类型 → exit 1、stdout 空、stderr 给原因。② 条目模式为 `100644`/`100755`（普通文件）时，不论工作区最终类型或执行位如何，都先只用 `git check-attr -z filter -- <P>` 检查该路径的 `filter` 属性（属性名在单个 `--` 之前，输出 `<path>\0filter\0<info>\0`；查询失败 → exit 1、stdout 空、stderr 给原因）。不得仅凭 `<info>` 字面值为 `unspecified`、`unset` 或 `set` 就视为无驱动：把完整 `<info>`（包括空字符串）当作候选驱动名 n，按 Git 的正常配置规则作只读查询（不限定 `--local`；例如逐名查询 `git config --get filter.<n>.clean` 与 `git config --get filter.<n>.process`；查询本身出错也 exit 1），只要存在 `filter.<n>.clean` 或 `filter.<n>.process`（包括 n 恰为 `set`、`unset`、`unspecified`、空字符串，或配置值恰好为 `set` 的情形）就 exit 1、stdout 空、stderr 说明不执行外部 filter，不执行 hash-object。n 为空字符串时查询的正是 `git config --get filter..clean` 与 `git config --get filter..process`；不得因 n 为空而跳过查询或当作未指定。`git check-attr --all` 同样不能区分这些情形，不能替代该判定；此门槛是保守拒绝，无法确认无驱动时不得继续。只有两个配置键都不存在才继续：工作区不是普通文件 → 候选；是普通文件则以自身 `lstat` 的任一执行位对应 `100755` 比较，执行位不同 → 候选；同为普通且执行位一致 → 用不带 `-w` 的 `git hash-object --path=<P> -- <P>` 取按 Git 内建 clean 过滤（text/eol、working-tree-encoding 等，含换行归一）后的 blob 对象 ID，与 HEAD 条目的对象 ID 不同即候选；命令失败 → exit 1、stdout 空、stderr 给原因。工作区没有 Unix 执行位语义的平台（如 Windows）不比较执行位；内容/类型仍按此比较。③ 条目模式为 `120000`（符号链接）→ 工作区须为符号链接，否则候选；同为符号链接则用 `git cat-file blob <HEAD 条目的对象 ID>` 的目标原始字节与工作区 `readlink` 的原始字节比较，不同即候选。④ 类型、执行位与过滤后的 blob 都相同才不是候选；仅 index 与 HEAD 不同（暂存修改、暂存删除后写回相同最终字节）或仅 mtime/stat 不同而工作区最终状态与 HEAD 相同的不算。所有 Git 调用都带 `GIT_NO_LAZY_FETCH=1`；读取当前操作实际所需对象失败时（如 HEAD commit/tree 缺失、`cat-file` 要读的符号链接目标 blob 缺失）也按 exit 1、stdout 空、stderr 给原因处理，不懒取、不访问网络、不写 `.git` 对象；仅缺未被读取的 HEAD 普通文件 blob（本分支只使用 ls-tree 的条目 OID 与 hash-object 结果）不要求失败。按 ticket 去重，每个 ticket 只看当前计划；同 ticket 其他旧 PLAN 即使也未提交不参与计数。恰好 1 个候选 → stdout 给该路径，exit 0。0 个 → exit 1，stderr 说没有未提交的 ticket 当前计划。多个 → exit 2，stdout 空，stderr 逐行列 `<ticket>: <path>` 并提示用 `/loop-review plan <ticket>` 指定，不按 mtime、编号或印象挑。
- **TARGET 是 ticket 编号**（如 `VZS-36`）：须是单个安全目录名（非空、不为 `.`/`..`、不含 `/`、`\` 或 NUL，且 `docs/tickets/<target>/TICKET.md` 存在）；取该 ticket 当前计划，不看是否未提交，也不看其他 ticket。无 TICKET、编号不合法、`当前计划：无`、链接非法或目标文件不存在都 exit 1。
- **TARGET 是计划路径**：先把 `\` 统一换成 `/`，再按 `/` 分段；只接受 `docs/tickets/<ticket>/plan/PLAN-<n>.md` 或 `docs/milestones/<version>/plan/PLAN-<n>.md`，其中 `<n>` 是非前导零的正整数、各目录段不是 `.`/`..`、不含空段；该文件必须存在且不是目录。返回这段仓库相对 POSIX 路径（所有平台都接受 `\` 作分隔，输出统一用 `/`）；不管它是否当前计划或未提交。其它路径、越出仓库或不存在都 exit 1。
- **输出契约**：除帮助外，成功时 stdout 只有一行仓库相对 POSIX 路径（行尾换行随平台，可为 LF 或 CRLF；调用者去掉末尾一个 LF 或 CRLF 得到路径；跨实现比较只比较该归一化后的路径字节，不比较终止换行）并 exit 0，stderr 为空；默认多候选 exit 2、stdout 空；其它失败 exit 1、stdout 空，stderr 给原因。`-h`/`--help` 按上条 exit 0，stdout 为用法文本（不要求与路径一行或跨实现逐字一致，但必须包含可选 TARGET 与退出码含义）。调用者只用退出码和 stdout 的路径行动：非零就不启动评审，不自行换算法、不从 stderr 猜路径，也不降级去评已提交当前版或旧版；帮助调用只展示用法，不启动评审。
- **测试**：新增 `.agents/skills/loop-review/tests/test_select_plan.py`，用标准库 `unittest` 在临时目录建真实 Git 仓库（不碰当前仓库），用同一套用例调用每个可用实现并断言：无参数唯一候选、0 候选、两个 ticket 未提交时 exit 2 且 stdout 空、stderr 含两个 ticket 与指定提示；同 ticket 多个 PLAN 只按当前计划计；untracked、worktree 修改、只改 index；当前计划在工作区缺失或已删除 → exit 1、stdout 空、stderr 给原因（不当成少一个候选）；显式 ticket 的当前计划已提交仍成功且不受其他 ticket 影响；显式路径可非当前/已提交；非法 TICKET（重复/缺字段/坏链接）、`当前计划：无`、非法 path/ticket、未知选项、多余参数（含裸 `--` 与 `-- VZS-36`；除帮助外任何以 `-` 开头的参数都是未知选项，不把 `--` 当选项终止符）；`-h`、`--help`、`VZS-36 --help`、`--help VZS-36` 及 help 与未知选项同现均 exit 0 且 stdout 含用法与退出码含义（帮助任意位置优先、不再检查其他参数）。还要覆盖：内容与 HEAD 相同但文件 mtime 改到 index 记录之前 → 非候选且 `.git/index` 字节哈希不变；`git rm --cached` 后写回相同字节 → 非候选；HEAD 为普通文件且 clean 过滤后 blob 相同（如 eol=lf 的 CRLF 工作区）→ 非候选，过滤后 blob 不同才候选；同内容但执行位变化、符号链接目标或类型变化 → 候选；被忽略但 HEAD 无条目的新计划 → 候选；已入 HEAD 且工作区内容干净的普通计划文件走完整默认比较，不因 check-attr 失败：设 ticket A 的当前计划为它、另一个 ticket B 有唯一未提交当前计划时，默认选择 exit 0 且 stdout 只返回 B；只有该干净文件时按 0 候选处理（exit 1，stderr 是 0 候选提示而不是查询错误）。对 HEAD 条目为普通文件的当前计划，`filter` 属性指定会写 sentinel 的驱动时，选择器在 hash-object 前 exit 1、stdout 空、stderr 给原因，sentinel 不存在且仓库快照不变：覆盖普通驱动名 `evil` 和字面名 `filter=set`、`filter=unset`、`filter=unspecified`（分别配置同名 `filter.set.clean`/`filter.unset.clean`/`filter.unspecified.clean`，或 process 驱动）、空字符串 `<info>`（`* filter=` 配 `[filter ""]` 的 clean 与 process 驱动，配置键 `filter..clean` / `filter..process`），也覆盖布尔 `filter`、`-filter` 在同名配置存在时被保守拒绝；还覆盖 HEAD 为普通文件而工作区类型或执行位不同且存在有效 filter 驱动时仍先 exit 1，证明 filter 检查先于类型/执行位；无驱动时这些类型/执行位差异才作为候选；部分克隆/promisor 缺实际要读取的对象时设 `GIT_NO_LAZY_FETCH=1` 后明确失败、exit 1、stdout 空、不新增对象文件（对象均已本地存在时正常判定）；缺对象用例覆盖 HEAD commit/tree 或符号链接目标 blob 等实际读取对象，仅缺未被读取的 HEAD 普通文件 blob（ls-tree 有 OID，hash-object 无需读它）不要求失败、正常判定。只读断言由文件系统直接取快照：运行前不先跑可能刷新 index 的 Git 命令，立即记录 `.git/index` 的字节 SHA-256 及仓库（含 `.git`）全部文件的路径和内容哈希，运行后立即重算必须一致、无新增或缺失文件。每个用例对当前可用的 Python、Node.js、Bash、PowerShell 实现都跑一遍，结果都通过才算该可用实现通过；Windows 上另调用 `.bat`。测试驱动调用 Python 时用 `sys.executable`，Windows 调 `.ps1` 时加 `-NoProfile -ExecutionPolicy Bypass -File` 并另用 `.bat` 入口，不硬编码 `.venv/bin/python` 或 POSIX 路径。测试驱动只跳过本机确实没有的运行时的实现并列出未验证，不把跳过算通过、不用 mock 代替真实 Git、不要求各语言的 stderr 文案逐字相同。跨实现比较：非帮助用例逐项断言相同退出码；成功 stdout 去掉末尾一个 LF 或 CRLF 后逐字节为同一路径，失败（含默认多候选）stdout 为空；stderr 只断言语义所需内容。帮助文本不逐字比较，各实现只要求 exit 0、stdout 非空且含用法（可选 TARGET）与 0/1/2 退出码含义。

#### 1.6 配套 README `.agents/skills/loop-review/README.md`

新增面向使用者的说明文档，标题为 `# loop-review`。它解释这个技能是什么、为什么存在、怎么用、会怎样走流程；`SKILL.md` 仍是代理执行的规则来源，README 只作面向人的说明与索引，不复制整份规则、不另加流程或例外。README 写稳定的行为与限制，不写本次修订经过、轮次日志或开发对话。

- **背景及原因**：原计划评审循环只服务计划；代码改动也需要同等的独立评审与复核。一次评审容易受单一视角影响，作者自评又有盲区，所以每轮让评审员与复核员由两个不同角色承担，另一名全新、独立、只读的评审代理复核，作者按证据处置，修订后重评，同一版双通过才结束。说明为什么要把这套循环泛化到代码，以及为什么技能不限定具体 agent，由当前环境提供满足独立上下文要求的评审执行者。
- **用法**：说明 `/loop-review plan` 与 `/loop-review code` 各做什么；`plan` 后可显式给 ticket 编号或计划路径，不带目标时按上述默认规则（未提交的 ticket 当前计划，候选 ticket 恰好一个才评；0 个或多个不评，多个给指定提示）；多个 ticket 时用 `/loop-review plan <ticket>`；模式缺失或不明时先问。说明评审通过不等于获准开始实现或提交，结果汇报包含什么。给出选择脚本的用途、运行命令（列出 Python、Node.js、Bash、PowerShell 与 Windows `.bat` 的可用调用方式，不假设只有 Python）、成功路径输出及 0/1/2 退出含义、`-h`/`--help`（任意位置优先、exit 0，打印用法与退出码含义）；说明它是只读选择工具，不评审，各实现遵守同一契约；有效 `filter` 配置驱动（包括空字符串与 `set`/`unset`/`unspecified` 等字面名）或部分克隆缺少实际读取对象时会明确拒绝，不执行外部 filter、不懒取（仅缺未被读取的普通文件 blob 不要求失败）。示例中的路径从仓库根目录起。
- **流程**：逐步说明作者准备并固定输入 → 独立评审代理评审 → 另一名独立评审代理复核 → 作者逐条核实处置 → 在用户已授权修改时修订并形成新版本 → 两名全新的独立评审代理重评，直到同一版评审与复核都通过。写清通过门槛（没有未处理的阻断或重要问题、逐条处置记录）、评审 `F<轮>-<序号>` 与复核 `A<轮>-<序号>` 的用途、作者可以决定次要不改但决定改就按修订重审、评审与复核结论不一致或需用户决定时暂停、用户暂停后不自行恢复、每轮角色不能兼任或复用、作者不能自评、无法提供独立评审执行者时暂停。用角色描述，不写具体 agent、模型或宿主工具名。
- **模式差异与边界**：计划模式只评审计划版本，停在计划阶段，只有获授权时由作者用计划 CLI 写下一版，通过不等于批准开始实现。代码模式评审当前工作区相对 HEAD 的全部未提交改动（HEAD 树与工作区最终状态逐路径比较得到的差异及新增/修改完整内容），用 `W` 固定内容版本；默认只读，只有用户明确要求才修改代码，改后换两名全新的独立评审代理重审；不自动暂存、提交、推送或合并；不包含 PR 或提交范围。给出文件指引：`SKILL.md` 是完整规则，`select_plan.py`、`select_plan.js`、`select_plan.sh`、`select_plan.ps1` 是遵守同一契约的四份独立实现，`.bat` 只是转发 `.ps1` 的入口（只选择计划），`tests/test_select_plan.py` 验证各实现的选择规则，`scripts/AGENTS.md` 是后续维护约定（改任一选择实现或契约须同步全部实现、测试与文档）。

#### 1.7 脚本维护约定 `.agents/skills/loop-review/scripts/AGENTS.md`

在技能脚本目录内置 `AGENTS.md`，标题 `# loop-review scripts`。它面向后续修改这些脚本的人（含代理），只说明必须遵守的同步修改约定与验证步骤；唯一规范契约是 `../SKILL.md` 计划模式内标题为 `### 1.5 计划选择脚本` 的小节，`../tests/test_select_plan.py` 只是可执行验证，不是另一份规范。本文件只写维护约定，不写第二套规则。`../README.md` 的文件指引提到它；`../SKILL.md` 不引用、不读取、不依赖本文件，避免把给维护者的约定带进执行规则。

- **范围**：进入 `scripts/`，或改 `../tests/test_select_plan.py`、`../SKILL.md` 的计划选择规则、`../README.md` 的脚本用法之前先读它。列出的五个入口遵守同一契约；其中 `select_plan.py`、`select_plan.js`、`select_plan.sh`、`select_plan.ps1` 是四份独立实现，`.bat` 是只转发 `.ps1` 的入口，不是独立实现。
- **一处变化，全部同步**：修改任一 `select_plan.*`（包括行为等价的翻译、重构、注释或格式改动），或选择契约、测试、README 的脚本用法时，都须在同一次改动中检查并同步四份独立实现、`.bat` 入口、`../tests/test_select_plan.py`、`../SKILL.md` 与 `../README.md` 的相关段落；不得以“未改变输出”或“仅文档修改”为由只改一处。即使从文档或测试发现契约变化，也反向检查全部实现。不得只改某一种语言、留下旧版规则或让文档与实现分叉。新增或删除一个 `select_plan.<ext>` 入口时，同次更新清单、其余实现所需契约测试、SKILL 与 README 的调用方式；新增入口必须遵守 1.5 共同契约而不是另起规则。不得使用第三方依赖或把只读选择工具改为写文件、写 git 状态。
- **改动后验证**：按 1.5 的同一套 unittest 逐项运行所有当前可用的实现（覆盖默认与显式目标、退出 0/1/2、非法 TICKET 与路径、缺失或删除的错误语义、帮助优先级、参数错误、只读性）；缺运行时只可记为未验证，不得用 Python 的结果代替全部；某个可用实现失败就停下修复。再在仓库根用每个可用入口跑 `--help` 与当前仓库一个带当前计划的 ticket 编号和该计划路径（不依赖固定版本号）。实现保持只读、无第三方依赖及 1.5 的版本与平台限制；`.bat` 继续只转发 `.ps1`，不复制判定逻辑。
- **维护边界**：本文件只写更新脚本时应同时改什么与怎样验证，不另立或改写 1.5 的行为。`SKILL.md`、`README.md`、`scripts/AGENTS.md` 不得互相矛盾，也不得提已删除的旧入口；不保留旧入口。

### 2. 删除 `plan-review-loop` 旧入口

`plan-review-loop` 不再保留。删除 `.agents/skills/plan-review-loop/SKILL.md`，若目录已空一并删除 `.agents/skills/plan-review-loop/`。不改写成兼容或指针文件，不在 `loop-review` 的 `SKILL.md`、README 或根 README 中提旧入口或旧触发词；用户要求的是移除这个技能，不再维护双入口。历史计划、工单评论里已有的旧名字保持原样，不改旧文档。根 `README.md` 的旧索引行改为指向 `loop-review` 的新行（见 3）。验收在交付的技能与 README 中检索 `plan-review-loop` 应无命中，旧技能目录不存在。

### 3. README 索引

只改 `README.md:95` 一行：

旧行：

```
| [计划评审循环](.agents/skills/plan-review-loop/SKILL.md) | 每版计划由独立评审员评审、另一名复核员复核，按证据修订直到同一版通过 |
```

新行：

```
| [评审循环](.agents/skills/loop-review/SKILL.md) | `/loop-review plan` 与 `/loop-review code`：每版计划或当前未提交代码由独立评审员评审、另一名复核员复核，按证据修订直到同一版通过 |
```

不新增「计划评审循环」行，不改其他 README 内容。

### 4. 不做的改动

- 不改 `.agents/docs/rules/AGENTS.md`（它是仓库约束索引，不是技能脚本约定）。
- 不改业务源码、现有测试、工单状态或目标版本；不新增特定宿主的插件或界面按钮；不暂存、不提交。现有 ticket/milestone CLI 亦不改；唯一例外是用户 2026-12-30 01:47 明确授权的 `.agents/skills/ticket_core.py` 计划编号排序修复（仅将编号列表按整数排序后校验连续性；已用于提交 PLAN-10，现已暂存，必须保留到本计划实施提交，不属于 `loop-review` 交付）。该文件不再新增其他改动。
- 不新增 PR、提交范围、变更路径过滤或自动修到通过之外的接口。
- 变更范围（除 CLI 自动维护的工单/计划产物）：新增 9 个文件——`.agents/skills/loop-review/SKILL.md`、`.agents/skills/loop-review/README.md`、`.agents/skills/loop-review/scripts/AGENTS.md`、`.agents/skills/loop-review/scripts/select_plan.py`、`.agents/skills/loop-review/scripts/select_plan.js`、`.agents/skills/loop-review/scripts/select_plan.sh`、`.agents/skills/loop-review/scripts/select_plan.ps1`、`.agents/skills/loop-review/scripts/select_plan.bat`、`.agents/skills/loop-review/tests/test_select_plan.py`；删除 1 个旧技能文件（连同空目录）`.agents/skills/plan-review-loop/SKILL.md`；修改根目录 `README.md` 的索引行；另有唯一授权例外：`.agents/skills/ticket_core.py` 的 `plan_numbers.sort()` 一行（用户 2026-12-30 01:47 授权用于提交 PLAN-10，现已暂存，必须保留）。合计 12 个路径。不保留兼容入口、不新增其他脚本。只允许在 `.gitignore` 已忽略的 `.cache/loop-review/` 写原文备份、草稿与验证脚本，它们不是交付物。

## 实施步骤

1. 改写前把暂存区旧原文备份到被忽略目录：`.cache/loop-review/original-plan-review-loop-SKILL.md` 保存 `git show :.agents/skills/plan-review-loop/SKILL.md` 的 67 行全文，`.cache/loop-review/original-README.md` 保存暂存版 README（含第 95 行旧索引）；核对备份与当前 index 一致。`.cache` 被 `.gitignore:21` 忽略。
2. 新建 `.agents/skills/loop-review/SKILL.md`，按 1.1–1.4 写全公共规则、计划模式、代码模式；计划模式内按 1.3 单列标题为 `### 1.5 计划选择脚本` 的小节，写全本计划 1.5 的共同行为契约（TICKET 解析、TARGET 与帮助、默认候选、退出码与输出、只读限制），不写测试实现细节，也不引用 `scripts/AGENTS.md`；写明角色通用、不写死 agent/模型/工具名、模式读取、计划开头按该小节用可用实现运行选择脚本并根据退出码行动、`W` 的逐字节编码。不写旧 `plan-review-loop` 入口提示。
3. 新建 `.agents/skills/loop-review/README.md`，按 1.6 写背景及原因、用法、流程、两种模式差异与边界，列出多语言选择脚本调用方式；不写旧入口，不写开发经过，不绑定具体 agent。
4. 新建 `.agents/skills/loop-review/scripts/AGENTS.md`，按 1.7 写脚本维护约定：位置与适用修改范围；修改任一 `select_plan.*`（含行为等价重构）或选择契约、测试、README 的脚本用法时，四份独立实现、`.bat` 入口、测试、SKILL 与 README 必须同次同步修改；写明唯一规范是 `../SKILL.md` 的 1.5 小节（计划模式内标题 `### 1.5 计划选择脚本`）、测试只是可执行验证；新增或删除入口的清单维护、改动后逐实现验证与边界；它是脚本更新约定，不另写一套规则，不提旧入口；`SKILL.md` 不引用或使用本文件。
5. 新建 `.agents/skills/loop-review/scripts/select_plan.py`，按 1.5 实现共同契约；只用 Python 标准库独立读取 TICKET 并解析当前计划，不导入 `ticket_core` 或任何第三方包；默认候选只用 `git ls-tree`、`git cat-file`、`git check-attr`、只读 `git config` 与不带 `-w` 的 `git hash-object`，不调用会刷新 index 的 `git diff`/`git status`/`git ls-files`；`hash-object` 前必须按 1.5 以 `git check-attr -z filter -- <P>` 的完整 info（包括空字符串）为候选名查有效 `filter.<n>.clean`/`.process` 配置（HEAD 普通文件先于任何类型/执行位分支；存在或无法确认即拒绝，不能凭 `set`/`unset`/`unspecified` 字面值放行），所有 Git 调用设 `GIT_NO_LAZY_FETCH=1` 且缺少实际读取对象时失败（仅缺未被读取的 HEAD 普通文件 blob 不要求失败）；入口设 `sys.dont_write_bytecode = True`，不写文件或 `.git/index`。
6. 新建 `.agents/skills/loop-review/scripts/select_plan.js`，按同一契约独立实现；只用 Node.js 标准库，不写文件。
7. 新建 `.agents/skills/loop-review/scripts/select_plan.sh`，按同一契约实现；兼容 Bash 3.2，不写文件。
8. 新建 `.agents/skills/loop-review/scripts/select_plan.ps1`，按同一契约实现；兼容 Windows PowerShell 5.1 和 PowerShell 7，不写文件。
9. 新建 `.agents/skills/loop-review/scripts/select_plan.bat`，只作为 Windows 转发入口调用同目录 `.ps1`，透传参数与退出码；找不到 PowerShell 就明确报错并 exit 1。
10. 新建 `.agents/skills/loop-review/tests/test_select_plan.py`，按 1.5 的测试清单在临时 Git 仓库覆盖各分支与只读性，对每个可用实现（Python、Node.js、Bash、当前可用 PowerShell；Windows 上包括 `.bat`）运行同一套用例，不修改当前仓库。
11. 删除 `.agents/skills/plan-review-loop/SKILL.md`；若其目录为空，一并删除该目录。不创建替代的旧入口文件。
12. 更新根 `README.md:95` 的索引行（见 3）。
13. 验证：
   - 检查新技能 frontmatter、README 标题与结构、`SKILL.md` 的计划模式内有标题为 `### 1.5 计划选择脚本` 的小节并承载完整共同契约且全文不引用 `scripts/AGENTS.md`、`scripts/AGENTS.md` 存在且位于脚本目录、相对引用 `../ticket/SKILL.md`、`../milestone/SKILL.md`、`scripts/select_plan.*` 等路径存在；新正文没有 `$ARGUMENTS` 或某个宿主的参数替换机制依赖；`SKILL.md`、README 没有旧入口或旧触发词；`.agents/skills/plan-review-loop` 已不存在；根 README 的旧索引行和旧链接已没有，新链接指向现存的 `loop-review/SKILL.md`。
   - 检查新技能正文、README、`scripts/AGENTS.md`、五个选择入口、测试没有绑定具体 agent/模型/宿主工具名（检索 `DSH|subagent|fork|claude|gpt|gemini` 应无命中）；独立评审与复核只写成角色、独立上下文、只读行为与环境不可用就暂停。
   - 核对 README 按 1.6 覆盖背景及原因、用法（两个入口、默认与显式 plan、选择脚本的各个实现及退出）、流程（独立评审、复核、作者处置、修订重审、同一版双通过、暂停）、两种模式差异与边界及文件索引；检查默认/显式规则、退出码与 SKILL 一致；它不逐条复制 SKILL，也不把开发经过写成说明；文件指引提到 `scripts/AGENTS.md` 的脚本维护约定。
   - 核对 `scripts/AGENTS.md` 按 1.7 写明适用修改范围、任一 `select_plan.*`（含行为等价重构）或选择契约、测试、README 脚本用法的变化都触发同次同步、新增或删除入口时更新清单与调用方式、改动后逐实现验证与只读边界；写明 SKILL.md 的 1.5 小节是唯一规范、测试只是可执行验证；不复制第二套规则；核对 `SKILL.md` 全文不引用或使用它。
   - 逐条比对备份的旧技能与 `loop-review` 的计划模式，确认没有丢失计划阶段边界、修订与结束规则；确认公共规则写清次要发现由作者决定是否本轮处理、决定处理后成立发现按修订升级；确认 `A` 新发现与评审发现同格式。
   - 多语言一致：先确认实施时实际可用的运行时。当前环境已知 Node.js 22.23.2、Bash 3.2.57；没有找到 `pwsh`/`powershell`。对每个可用入口在仓库根只读运行三次（不带 TARGET、`VZS-36`、`docs/tickets/VZS-36/plan/PLAN-11.md`），stdout 去掉末尾一个 LF 或 CRLF 后应恰为 `docs/tickets/VZS-36/plan/PLAN-11.md`、exit 0、stderr 空。调用前不得先运行可能刷新 index 的 Git 命令，要直接用文件系统读取并记录 `.git/index` 的字节哈希与仓库（含 `.git`）文件内容快照，调用后立即重算必须一致（无新增、缺失或改写）；之后再查 `git --no-optional-locks status --short --untracked-files=all` 只作附加检查。在 Windows 上按 1.5 的平台命令与路径执行（`.venv\Scripts\python.exe` 或 `python`，不是 `.venv/bin/python`）。PowerShell / Windows `.bat` 若实施时仍无对应运行时，不伪称跑过，报告未实机验证；不因 Python 通过就宣称全部语言通过。
   - 在 macOS/Linux 跑 `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m unittest discover -s .agents/skills/loop-review/tests -p 'test_select_plan.py' -v`。Windows 在 PowerShell 中设置 `$env:PYTHONDONTWRITEBYTECODE='1'` 后用 `.venv\Scripts\python.exe -B -m unittest discover -s .agents/skills/loop-review/tests -p "test_select_plan.py" -v`（或 `.venv\Scripts\python.exe` 替换为 `python`），不要把这条命令写成 cmd.exe 的单引号形式。逐实现看结果：Python、Node.js、Bash 及当前可用 PowerShell 必须全部通过（Windows 上还有 `.bat`）；缺少运行时的实现只可 skipped 并列明未验证，不能把 skipped 或只跑 Python 当作多语言全通过。测试须在临时目录的真实 Git 仓库覆盖 1.5 的 untracked、worktree 修改、只看 index、缺失/删除、多候选、显式目标、非法输入、clean 过滤、有效 filter 配置驱动拒绝（含 set/unset/unspecified 字面名及空字符串驱动名；会写 sentinel 时不能执行）、已入 HEAD 且干净普通计划文件回归、部分克隆缺实际读取对象时 `GIT_NO_LAZY_FETCH=1` 明确失败且不新增对象、执行位与符号链接、mtime/index stat 过期、暂存删除后写回同字节、被忽略的新计划及只读性；只读快照必须包含 `.git/index`，运行前后不得新增或修改仓库文件（含 `.git`）。
   - 做一次只读的实现前演练：按 1.4 的 `W` 算法对当前工作区连算两次取相同值；在 `.cache/loop-review/` 临时构造普通文件、未追踪文件、符号链接、路径缺失以及原为可执行的 tracked 文件被删除的孤立小样本，确认 F/L/M 记录头与字节边界（尤其 `L` 与 `M` 的执行位为 `-`）、改动样本字节会改变结果。演练脚本只放 `.cache/loop-review/`，不进入交付物；不要为测试 `W` 而改正式文件。
   - 用分层命令核对 Git 状态（这些诊断/展示命令都在 `git` 后加 `--no-optional-locks`，只避免刷新 index，不阻止 clean filter，也不作为对象或候选判据）：`git --no-optional-locks status --short --untracked-files=all`、`git --no-optional-locks diff --name-only HEAD`、`git --no-optional-locks diff --cached --name-only`、`git --no-optional-locks ls-files --others --exclude-standard`、`git --no-optional-locks diff --check`。预期工作区中旧技能为 `AD`（index 仍是原 67 行新增、工作区已删）、根 `README.md` 为 `MM`（index 仍是旧索引行），`.agents/skills/loop-review/` 下 9 个新增文件为 `??` 未追踪；逐一核对 12 个目标路径的最终状态（新增 9 文件内容、README 修改、旧技能删除、以及已获授权并已暂存的 `ticket_core.py` 一行修复），不只看 `git diff --stat`。除这 12 个路径及工单/计划产物外没有其它源码或测试改动。第 8 轮评审时 index 为上述 15 项（含 `ticket_core.py` 修复，但不含未追踪的 PLAN-11；`TICKET.md` 与 `docs/tickets/README.md` 的 index 仍是 PLAN-10 旧版），工作区另有未追踪的 PLAN-11。实施后核对旧技能为 `AD`、根 README 为 `MM`、9 个新文件未追踪；提交前须由用户明确决定暂存 PLAN-11/PLAN-12、最新 `TICKET.md` 与 `docs/tickets/README.md`、loop-review 的十个目标文件，清理旧技能 index 条目并保留 `ticket_core.py` 修复。本计划不执行 `git add`、`git commit`。
   - 运行 `.venv/bin/python .agents/skills/ticket/scripts/ticket.py check` 通过。
   - 用文件搜索核对交付的技能与 README 中没有 `plan-review-loop` 或旧触发词；历史工单和旧计划中的文字不要求清除。再检索新技能正文没有把 PR、提交范围或路径过滤当作入口。
14. 停下汇报改动与验证结果：说明旧 `plan-review-loop` 已删除；第 8 轮评审时 index 为前述 15 项（含 `M .agents/skills/ticket_core.py` 的唯一一行修复，但不含未追踪的 PLAN-11；TICKET 与工单列表的 index 仍是 PLAN-10 旧版），本计划不执行 `git add`/`git commit`。实施删除旧技能、修改 README 后旧的暂存快照仍会出现 `AD .agents/skills/plan-review-loop/SKILL.md` 与 `MM README.md`，9 个新文件未追踪。提交前须由用户明确决定并执行暂存修改与清理 index（例如用户确认后的 `git restore --staged .agents/skills/plan-review-loop/SKILL.md`）：把 loop-review 的十个新增/修改目标文件、最新 `TICKET.md` 与 `docs/tickets/README.md`、未追踪的 PLAN-11/PLAN-12 纳入暂存；必须保留已暂存的 `ticket_core.py` 修复，不可因清理 index 丢失它。本计划不执行也不授权 `git add`、`git commit`。汇报实际跑过哪些实现、哪些因没有运行时未验证。本计划不授权实施或提交。技能说明由宿主的发现机制加载，脚本由路径直接运行；当前宿主是否立即发现新增技能由它的加载/缓存机制决定，不把这一点当作文本交付失败；验收检查内容、引用与删除，汇报时如实提示需实际调用验证。

## 详细验收标准

1. `.agents/skills/loop-review/SKILL.md` 存在，frontmatter `name: loop-review`，description 同时提到计划与当前未提交代码、独立评审、复核、同一版通过、代码默认只读。
2. 技能明确两种入口与参数：`/loop-review plan` 进入计划模式（无目标按 1.3 默认选择，带 ticket 或计划路径是显式目标）；`/loop-review code` 进入代码模式且不接受范围目标；从用户消息的原词读取 `plan`/`code`，不依赖 `$ARGUMENTS` 或某个特定宿主的参数替换；无模式、未知模式或无法解析时才先问，不默认评审；计划与代码同时被要求时分开得出各自结论。
3. 公共循环规则完整：每轮独立评审与独立复核各由全新、独立、只读的评审代理承担、互不兼任、不复用；与作者及前轮评审上下文隔离（不能以作者自评或同上下文角色扮演代替）；提示词自包含不预置结论；评审用 `总体结论` 与 `F<轮>-<序号>`，复核用 `复核结论` 与 `A<轮>-<序号>`，新发现与评审发现同格式（级别、位置、问题、要求怎么改、依据），另报已核对与未验证项；作者逐条处置且不采纳有依据；结论不一致或未决不当作通过；修订即新版本并由两名全新独立评审代理重审；同一版双通过才结束；暂停条件和最少轮数约定保留；用户暂停后不自行恢复；「次要发现可列出，由作者决定是否本轮处理」保留，决定处理时成立发现须修订，只由次要问题引起的改动也升级重审；不能提供独立评审执行者时暂停。
4. 计划模式规则无遗漏：停在计划阶段、仅调用技能的作者代理在获授权时用计划 CLI、其余只读、不改源码/工单状态/目标版本、不开始实现不提交、通过不等于批准执行、旧计划保留、修订写「本次相对上一版的修订」、写完跑 `check`；默认与显式对象选择按第 2、13、15 条。原 `plan-review-loop` 的有用规则由 `loop-review` 保留，不要求旧入口文件存在。
5. 代码对象唯一定义为当前工作区相对 HEAD 的全部未提交改动，由 HEAD 树与工作区最终状态逐路径比较定义：HEAD 有而工作区缺失是删除；HEAD 无条目而工作区有是新增并逐个给完整内容；两侧都有但类型、执行位（有 Unix 执行位语义的平台）或原始字节不同是修改；一致不是差异。工作区路径集合按 1.4 的 P（HEAD 全部路径与工作区实际存在的 index/未追踪路径之并）。不得把 `git diff HEAD`/`git status` 输出当作对象或差异判据，`git rm --cached` 后写回同内容不得显示为删除新增；不含已提交历史、PR 或指定范围，不可自行缩小；暂存区仅是可选元数据不是被审对象；不得只列未追踪文件名。
6. 代码版本可固定、可重算、会传播：版本标识含 HEAD 完整提交与 tree ID 和 `W`；`W` 的算法符合 1.4 的字节编码（`loop-review-v1` 头、HEAD/TREE、按路径原始字节排序、`F`/`L`/`M` 与可执行位：`F` 取自身 `lstat` 的任一执行位，`L` 与 `M` 固定 `-`；字节长度、NUL 分隔、未跟随符号链接、SHA-256 小写十六进制），不含 diff 展示格式。`P` 为 HEAD 树全部路径与 `git ls-files -z --cached --others --exclude-standard` 中在工作区 `lstat` 实际存在的路径之并集；只有 index 的 AD 路径不并入，HEAD 有而工作区缺失仍记 `M`，同内容 `git rm --cached` 前后 `W` 相同。规范示例：原 `100755` 的 tracked 文件 `a` 删除后记 `M 1 0 -\n` 后接 `a\0\0`；符号链接 `link`→`target` 记 `L 4 6 -\n` 后接 `link\0target\0`。每轮输入与汇报带完整版本标识；评审员与复核员各自从当前工作区独立重算且开始、结束各比较一次，不一致停止并报「版本已变」，不把结论用于新内容；作者重新固定版本并换两名全新独立评审代理重审。
7. 固定输入完整：用户请求与是否明确要求修改、关联工单或计划与验收、适用约束、HEAD commit/tree、按 1.4 由 HEAD 树与工作区逐路径比较得到的差异清单（新增/修改给工作区完整内容，修改/删除给 HEAD blob 内容）、作者声称的验证；作者声称不是独立验证；固定输入不来自 `git diff HEAD`/`git status`，可选暂存状态元数据不计入 W；评审员可读完整源码但只以重算一致的版本为准；不把未提交改动当作已提交基线。
8. 代码评审覆盖正确性、边界与失败路径、回归、数据丢失或安全、资源清理、兼容性、完整上下文、测试断言与失败路径、文档同步、过度设计与仓库规则；发现写 `文件:行` 或 diff hunk 并附依据。
9. 代码模式写权限：默认只读，只处置和汇报；只有用户明确要求修改时才可改代码、测试及随行为更新的文档，范围限发现相关及被审/工单范围，不降验收；改完重算版本并重审；不自动 `git add`、`git commit`、`git push`、改分支/历史/工单状态；通过不等于批准提交、合并或发布；若用户另行授权提交使 HEAD 改变，按新 HEAD 重新固定版本，不沿用旧通过。结束汇报版本、文件、轮数、结论、处置、验证与未验证项以及暂存区旧内容风险。
10. 旧入口已删除：`.agents/skills/plan-review-loop/SKILL.md` 不存在，`.agents/skills/plan-review-loop/` 目录不存在；交付的 `loop-review/SKILL.md`、README、根 README 中没有 `plan-review-loop` 或旧「计划评审循环」入口/链接，不创建兼容或指针文件。历史计划及工单评论里已有的旧称不算现行引用。
11. 根 `README.md` 只把第 95 行改为 `[评审循环]` 指向 `.agents/skills/loop-review/SKILL.md`，描述点名 `/loop-review plan` 与 `/loop-review code` 并覆盖计划与代码；不再有旧「计划评审循环」行或指向旧技能目录的链接；`README.md` 其它行未改；相对链接目标都存在。新技能正文不以 PR、提交范围或路径过滤为入口。
12. 验证可核对：分层 Git 命令能看到工作区、暂存区、未追踪文件（这些诊断/展示命令在 `git` 后加 `--no-optional-locks`：`git --no-optional-locks diff --name-only HEAD`、`git --no-optional-locks diff --cached --name-only`、`git --no-optional-locks ls-files --others --exclude-standard`、`git --no-optional-locks status --short --untracked-files=all`、`git --no-optional-locks diff --check`），它们不作为对象或候选判据且不阻止 clean filter；`W` 算法经 `.cache/loop-review/` 的孤立样本演练能做普通文件、未追踪文件、符号链接、缺失、删除可执行 tracked 文件与字节变化，并覆盖 F/L/M 规范记录头（L、M 的执行位为 `-`）；逐一核对 12 个目标路径的最终状态（9 个新增文件、根 README 修改、旧技能删除、以及已获授权并已暂存的 `ticket_core.py` 一行整数排序修复），除这 12 个路径及工单/计划产物外没有源码或测试改动；`.venv/bin/python .agents/skills/ticket/scripts/ticket.py check` 退出 0；未执行 `git add` 或 `git commit`；备份 `.cache/loop-review/original-plan-review-loop-SKILL.md` 与原 index 的 67 行旧全文一致，`.cache/loop-review/original-README.md` 有旧 README 行；汇报明确快照：第 8 轮评审时 index 为 15 项（含 `ticket_core.py` 修复），但不含未追踪的 PLAN-11，且 `TICKET.md`/`docs/tickets/README.md` 的 index 仍为 PLAN-10 旧版；实施后的旧技能/README 为 `AD`/`MM`、9 个新文件未追踪；提交前须由用户明确决定暂存 PLAN-11/PLAN-12、最新 TICKET 与工单列表、loop-review 十个目标文件，清理旧技能 index 并保留 `ticket_core.py` 修复。
13. `/loop-review plan` 默认目标符合用户约定：从各 ticket 工作区 `TICKET.md` 的 `- 当前计划：` 取当前 PLAN 作为最新计划；只有当前计划的工作区最终状态与 `HEAD` 树条目不同的 ticket 才算候选：无 `HEAD` 条目（含被忽略的新文件）→ 候选；HEAD 条目为普通文件时，先于任何工作区类型/执行位判断，按 1.5 用 `git check-attr -z filter -- <P>` 取完整 info（包括空字符串）作为候选驱动名并只读查有效 Git 配置的 `filter.<n>.clean` / `.process`：存在（含 info 字面为 set/unset/unspecified 的命名驱动或空字符串）或无法确认就 exit 1、stdout 空、stderr 给原因，不执行 hash-object；确认无驱动后才比较类型、执行位与不带 `-w` 的 `git hash-object --path=<P> -- <P>` 按 Git 内建 clean 过滤后的 blob 对象 ID；符号链接比较目标原始字节；所有 Git 调用设 `GIT_NO_LAZY_FETCH=1`，缺实际读取对象时失败（仅缺未读取的普通文件 blob 不要求失败）、不懒取；仅 index 差异或仅 mtime/stat 不同而最终状态相同不算，不得以 `git diff`/`git status`/`git ls-files` 的路径列表判定（见 1.5）；同 ticket 其他旧 PLAN 未提交也不改选。ticket 的当前计划目标文件在工作区缺失或已删除时报错（exit 1、stdout 空、stderr 给原因），不进入候选统计、不当成候选少一个。候选 ticket 恰好 1 个才评它的当前计划；0 个或 2 个及以上都不启动评审代理并结束，多个时列出 ticket 与当前计划路径并提示 `/loop-review plan <ticket>` 指定。默认只选 ticket 计划，里程碑需显式路径。显式 `<ticket>` 取该 ticket 当前计划，不要求是否未提交、不看其他 ticket；显式计划路径评该份计划；目标无效时说明并退出。
14. 通用性：新技能正文、README、`scripts/AGENTS.md`、五种选择脚本与测试不绑定 DSH、具体 agent、模型、供应商或特定宿主的创建评审/参数替换机制，不出现 `subagent`、`fork` 等工具名；评审/复核只要求角色互斥、每轮全新独立上下文、只读行为，由当前环境可选的代理机制实现，不能提供就暂停，不以自评代替；替换 agent/宿主不需要改规则。入口仍按用户原话识别 `/loop-review plan` 与 `/loop-review code`。
15. 多种选择脚本实现完整且同契约：`.agents/skills/loop-review/scripts/` 下有 `select_plan.py`（Python 3，仅标准库，独立读取 TICKET 并解析当前计划，不导入 `ticket_core` 或任何第三方包，入口设 `sys.dont_write_bytecode = True`）、`select_plan.js`（Node.js 18+，仅标准库）、`select_plan.sh`（Bash 3.2+/Linux/Git Bash，无 Bash 4+ 专有特性）、`select_plan.ps1`（Windows 上 Windows PowerShell 5.1 与 Windows/macOS/Linux 上 PowerShell 7+）、`select_plan.bat`（Windows 薄转发到同目录 `.ps1`，`%~dp0` 定位，透传参数并用 exit /b 返回退出码，无独立判定逻辑）。四份独立实现不互相调用，五个入口都只读、不写文件、缓存或 `.git/index`、不调用评审代理；不以 `GIT_OPTIONAL_LOCKS=0` 代替只读设计。`-h`/`--help` 在 argv 任一位置出现即向 stdout 打印含可选 TARGET 与退出码含义的用法并 exit 0，不再检查其他参数；未出现时最多一个位置参数 TARGET；任何以 `-` 开头的参数（含裸 `--` 与 `-- VZS-36`）除帮助外均为未知选项，不把 `--` 当选项终止符，未知选项、多余参数 exit 1、stdout 空。无 TARGET 时读 `docs/tickets/*/TICKET.md` 工作区内容并取 `当前计划`：元数据只取第一个 `## ` 前，`- 当前计划：` 必须恰好一行，值 `无` 跳过，否则完整匹配 `[PLAN-N](plan/PLAN-N.md)`（N 非前导零）；链接/字段无效或当前计划目标文件在工作区缺失/已删除时报错（exit 1、stdout 空、stderr 给原因），不静默减候选。只把当前计划按 1.5 的 HEAD 树直接比较判为与 `HEAD` 不同的 ticket 计为候选：无 `HEAD` 条目（含被忽略新文件）即候选；有则：HEAD 条目为普通文件时，先于任何类型/执行位分支，按 1.5 用完整 info（包括空字符串）作候选名查 `filter.<n>.clean` / `.process`，存在（含字面 set/unset/unspecified 的命名驱动或空字符串）或无法确认就 exit 1、stdout 空、stderr 给原因且不执行 hash-object；确认无驱动后才比较类型、执行位、Git 内建 clean 过滤后 blob（用不带 `-w` 的 `git hash-object --path=<P> -- <P>` 与 HEAD 对象 ID 比较）或符号链接目标原始字节；所有 Git 调用设 `GIT_NO_LAZY_FETCH=1`，缺实际读取对象时失败、不懒取（仅缺未读取普通文件 blob 不要求失败）；仅 index 差异或 mtime/stat 不同而最终状态相同不算，不调用会刷新 index 的 `git diff`/`git status`/`git ls-files`；同 ticket 旧 PLAN 不计；1 个候选 stdout 一行相对路径、exit 0、stderr 空；0 个 exit 1，多个 exit 2 且 stdout 空、stderr 列 ticket 与 plan 路径并给指定提示。显式 ticket 只接受单个安全目录名且存在 TICKET；显式计划路径先统一 `\` 为 `/`，只接受 ticket/milestone 的现存 `plan/PLAN-<n>.md`，输出 `/`；所有非帮助失败 stdout 空、stderr 给原因；`-h`/`--help` 按前述最高优先 exit 0；未知选项/多余参数 exit 1。
16. 选择脚本测试：`.agents/skills/loop-review/tests/test_select_plan.py` 用标准库 unittest 在临时真实 Git 仓库（不改当前仓库）用同一套用例驱动每个可用实现，覆盖 1.5 的 unique/zero/multi、当前版与旧版、untracked/修改/仅 index、当前计划缺失或删除（exit 1、stdout 空、stderr 给原因）、显式 ticket/路径、非法 TICKET/路径、未知选项/多余参数（含裸 `--` 与 `-- VZS-36`，都 exit 1、stdout 空，不能当选项终止符）、`-h`/`--help`（含 `VZS-36 --help`、`--help VZS-36` 及 help 与未知选项同现）；还要覆盖 mtime 改到 index 记录之前但内容干净、`git rm --cached` 后写回相同字节、clean 过滤后 blob 相同与不同、有效 `filter` 配置驱动（含普通驱动名以及 `filter=set`、`filter=unset`、`filter=unspecified` 各自配同名 clean/process、空字符串 `<info>`（`* filter=` 配 `[filter ""]` 的 clean 与 process 驱动，配置键 `filter..clean` / `filter..process`）、布尔 `filter` 和 `-filter` 的保守拒绝、HEAD 普通文件类型/执行位不同且 filter 驱动存在的组合）会写 sentinel 时 exit 1 且 sentinel 不存在、已入 HEAD 且工作区干净的普通计划文件正常走默认比较（与另一唯一未提交候选共存时 exit 0 只返回后者；只有它时为 0 候选）、部分克隆缺实际读取对象时 `GIT_NO_LAZY_FETCH=1` 明确失败且不新增对象（对象本地齐全则正常；仅缺未被读取的 HEAD 普通文件 blob 不要求失败）、执行位与符号链接变化、被忽略的新计划，以及全部只读性断言：调用前不得先运行可能刷新 index 的 Git 命令，直接用文件系统记录 `.git/index` 的字节 SHA-256 及仓库（含 `.git`）全部文件的路径和内容哈希，调用后立即重算必须一致、无新增或缺失文件。非帮助用例对当前可用的 Python、Node.js、Bash、PowerShell 实现逐项断言相同退出码、成功 stdout 去掉末尾一个 LF 或 CRLF 后的路径字节相同、失败 stdout 为空，stderr 只断言语义所需内容（不要求文案逐字相同）；帮助用例不逐字比较文本，只断言 exit 0、stdout 非空且含用法（可选 TARGET）与 0/1/2 含义；Windows 上还调用 `.bat`。在 macOS/Linux 跑 `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m unittest discover -s .agents/skills/loop-review/tests -p 'test_select_plan.py' -v`；Windows 在 PowerShell 中设置 `$env:PYTHONDONTWRITEBYTECODE='1'` 后用 `.venv\Scripts\python.exe -B -m unittest discover -s .agents/skills/loop-review/tests -p "test_select_plan.py" -v`（或把解释器换成 `python`）。测试驱动调用 Python 时用 `sys.executable`，Windows 调 `.ps1` 时加 `-NoProfile -ExecutionPolicy Bypass -File` 并另用 `.bat` 入口，不写死 `.venv/bin/python` 或 POSIX 路径。当前可用的 Python、Node.js、Bash 等实现必须全部通过；没有运行时的实现只允许 skip 并明确记录未验证，不能把 skip 或只跑 Python 算全部通过。另在真实仓库用每个可用入口（无参数、`VZS-36`、`docs/tickets/VZS-36/plan/PLAN-11.md`）都输出同一路径、exit 0、stderr 空，且调用前后 `.git/index` 字节哈希与仓库（含 `.git`）文件快照相。
17. 新技能自带 README：`.agents/skills/loop-review/README.md` 存在，标题 `# loop-review`，讲清背景及原因（为什么计划与代码共用独立评审与复核循环、为什么评审与复核分开且每轮换新、为什么泛化为通用 skill）、用法（`/loop-review plan` 与 `/loop-review code`、plan 默认与显式目标、多 ticket 退出及指定举例、按平台给出 Python/Node.js/Bash/PowerShell/Windows `.bat` 选择脚本调用及退出含义：macOS/Linux 的 `.venv/bin/python`、Windows 的 `.venv\Scripts\python.exe`/`python`，Windows 直调 `.ps1` 要 `-ExecutionPolicy Bypass` 或推荐 `.bat`；通过不等于授权）、流程（固定输入、独立评审、独立复核、作者处置、获授权后修订再重审、同一版双通过、暂停条件）和两种模式差异与边界及文件指引（列出四份实现、`.bat` 入口、测试与 `scripts/AGENTS.md` 维护约定）；不提已删除的 `plan-review-loop`；与 SKILL 不矛盾，不逐条复制规则，不写开发经过，不绑定具体 agent/模型/宿主；相对链接/路径存在；并说明有效 `filter` 配置驱动（包括空字符串与 `set`/`unset`/`unspecified` 等字面名）或部分克隆缺少实际读取对象时会明确拒绝，不执行外部 filter、不懒取（仅缺未被读取的普通文件 blob 不要求失败）。
18. 多语言一致性可复核：测试输出逐实现列出结果；Python、Node.js、Bash 在当前 `node 22.23.2` / `bash 3.2.57` 环境下全部通过；PowerShell 5.1/7 与 Windows `.bat` 在其可用环境用同一测试通过，当前环境没有 `pwsh`/`powershell`/Windows 时以静态核对与明确未验证汇报，不伪称通过；若某实现可用但行为与契约不符，验收不通过，不放宽容差掩盖分歧。
19. `.agents/skills/loop-review/scripts/AGENTS.md` 存在且标题与位置符合 1.7：它是脚本维护约定，不是第二套规则。内容写明适用修改范围（scripts/ 与测试、SKILL、README 的脚本用法段落）；修改任一 `select_plan.*`（含行为等价重构），或选择契约、测试、README 的脚本用法，都须在同一次改动中检查并同步四份独立实现、`.bat` 入口、测试、`SKILL.md` 与 `README.md`，不得以未改变输出或仅文档修改为由只改一处；写明唯一规范是 `../SKILL.md` 计划模式内标题为 `### 1.5 计划选择脚本` 的小节、`../tests/test_select_plan.py` 只是可执行验证；写明改动后逐实现验证、新增或删除入口要更新清单与调用说明、保持只读与平台限制；README 文件指引提到它，三份文档不矛盾，且不写旧入口；`SKILL.md` 全文不引用、不读取、不依赖 `scripts/AGENTS.md`。
20. `.agents/skills/loop-review/SKILL.md` 的计划模式内存在标题为 `### 1.5 计划选择脚本` 的小节，载有本计划 1.5 的完整共同行为契约（TICKET 解析、TARGET 与帮助、默认候选、退出码与输出、只读限制），且与本计划 1.5、验收 15/16 的预期以及 `scripts/AGENTS.md` 所指的 1.5 一致；`SKILL.md` 不引用、不读取、不依赖 `scripts/AGENTS.md`。
21. 选择脚本绝不写入：默认候选直接比较 HEAD 树条目，只用 `git ls-tree`、`git cat-file`、`git check-attr`、只读 `git config` 与不带 `-w` 的 `git hash-object` 等只读 plumbing，不调用 `git diff`、`git status`、`git ls-files`，不以 `GIT_OPTIONAL_LOCKS=0` 代替只读设计；所有 Git 调用设 `GIT_NO_LAZY_FETCH=1`，部分克隆缺实际读取对象时 exit 1、stdout 空（仅缺未读取的 HEAD 普通文件 blob 不要求失败），不懒取也不写 `.git`；调用 `hash-object` 前按 1.5 查有效 filter（完整 info（包括空字符串）作候选名，查询 `filter.<n>.clean`/`.process`；不得因 info 为空跳过查询，也不得凭 set/unset/unspecified 字面值放行；HEAD 普通文件在任何类型/执行位分支之前检查），存在有效驱动或无法确认就 exit 1、stdout 空、stderr 给原因，不执行外部 clean/process filter；调用前直接由文件系统记录 `.git/index` 的字节 SHA-256 及仓库（含 `.git`）全部文件的路径和内容哈希，调用后立即重算必须完全一致，无新增、缺失或改写；测试覆盖内容干净但 mtime 早于 index 记录的 stat 过期场景并断言 `.git/index` 字节不变，会写 sentinel 的外部 filter（含 set/unset/unspecified 命名驱动、空字符串驱动名 `* filter=` 配 `[filter ""]` clean/process 与布尔 filter）不执行且快照不变、部分克隆缺实际读取对象不懒取不新增对象，也覆盖 `git rm --cached` 后写回相同字节；默认比较含类型、执行位、Git clean 过滤后 blob 与符号链接目标，不以路径并集判定候选。
22. 代码模式对象、固定输入与只读边界：`W` 的 P 由 HEAD 全部路径与工作区实际存在的 index/非忽略未追踪路径并集构成，index-only AD 路径不并入且不改变 W；固定输入不来自 `git diff HEAD`/`git status`，只由 HEAD tree 与工作区逐路径比较；同内容 `git rm --cached` 不算删除或新增；保留的 status/diff 辅助检查带 `--no-optional-locks`（只防刷新 index，不防 clean filter）；所有 Git 对象读取设 `GIT_NO_LAZY_FETCH=1`，缺实际操作所需对象时停止不懒取（仅缺未被读取的普通文件 blob 不要求失败）。

## 风险与恢复方式

- 保留旧 `plan-review-loop` 会继续被发现或链到已取消的旧规则 → 按用户要求删除其 SKILL 与空目录，不建兼容指针，`loop-review` 的 SKILL、README 与根 README 都不再提旧名；验收检查目录不存在、交付文件无旧引用；历史计划与评论不改。
- 用户只说 `/loop-review` 或模式写错被当成某种模式 → 正文要求先问，不默认；`/loop-review plan` 不带目标则按 1.3 默认选择；README 点名两个入口。
- 多个 ticket 都有未提交当前计划时自作主张选一个 → 默认不派评审，列出 ticket 与计划路径并退出，提示 `/loop-review plan <ticket>` 指定；只有显式 ticket 或计划路径才评单份计划。同一 ticket 有多个未提交旧 PLAN 时只取 `TICKET.md` 的当前计划，不按修改时间或目录最大编号挑。
- 显式指定仍被未提交条件或其他 ticket 拦住，或把暂存区旧快照当未提交 → 显式 ticket 取该 ticket 当前计划，不看其他 ticket，也不要求是否未提交；显式计划路径直接评该份计划。默认按 1.5 的 HEAD 树条目直接比较判断未提交，只看 index 或 mtime/stat 不同不算；显式指定可评已提交计划。
- 代码模式被误读为默认可写或可提交 → 明文写默认只读、修改须明确指令、通过不等于批准合并；所有 git 写操作需用户明确指令并遵守仓库规则；未获授权时只记录处置。
- 同一 HEAD 下工作区内容可任意不同，或评审中途被改 → 用全文件内容清单的 `W`（含未追踪完整内容、类型与执行位）固定；评审员与复核员独立重算并在开始/结束比较，不一致停止并按新版本重审；只读要求禁止写缓存，避免自己造成漂移。
- `W` 依赖 diff 展示配置、index 或漏掉未追踪内容 → `W` 由 HEAD 树与工作区实际状态定义，不用 diff 输出；`P` 为 HEAD 全部路径与工作区实际存在的 index/非忽略未追踪路径之并，AD ghost 不并入；普通文件、符号链接、缺失都有记录：F 用自身 lstat 的任一执行位，L/M 的 x 固定为 `-`；给出规范示例，实施前演练覆盖，暂存删除后写回同字节不改变 W。
- 暂存区仍是旧快照，用户只提交暂存内容会漏掉修订 → 代码模式评审看工作区最终内容，结束汇报和本计划实施步骤都提示暂存区状态；提交前须由用户明确暂存相关文件，不自动 `git add`，不宣称 index 可长期取回原文。
- 工作区有无关改动时自行缩减范围会漏审或伪称通过 → 本版不设范围，评审覆盖整个工作区未提交改动；有无关改动就在发现中指出，由用户决定先整理或另开评审，不能静默忽略。
- 只读评审跑测试会写缓存、产物或数据库并改变 `W` → 只运行不写状态的检查；会写仓库的测试不运行，在未验证项写明；临时文件只放系统临时目录并清理。
- 修订可能越出被审范围 → 只改与发现相关、被审改动或工单范围内的代码、测试和随行为更新的文档；超范围或需产品取舍时暂停询问；不降验收。
- 技能是说明文档，结构检查不能证明当前会话能立即发现它 → 不同宿主可能缓存技能目录或用不同的加载方式；验收检查文本格式、引用与旧入口已删除，不把「当前会话马上出现新条目」当作验收，后续由用户实际调用验证。
- 旧技能全文仍在 index，工作区删掉后若只暂存新文件会把旧技能再次带进提交；`ticket_core.py` 的一行修复若被清理 index 会丢失 → 改前把旧全文与暂存版 README 备份到被忽略的 `.cache/loop-review/`；第 8 轮评审时 index 为 15 项（含 `ticket_core.py` 修复），但不含未追踪的 PLAN-11，且 `TICKET.md` 与 `docs/tickets/README.md` 的 index 仍为 PLAN-10 旧版；结束后明确旧技能 `AD`、README `MM`、9 个新文件未追踪，提示用户提交时保留 `ticket_core.py` 修复并另需清理旧技能 index、把十个新增/修改的 loop-review 目标文件、最新 TICKET 与工单列表以及 PLAN-11/PLAN-12 纳入暂存（由用户明确决定）；不自动执行 `git add`、`git commit`。
- 评审可能拖延或用户暂停 → 当前环境无法提供独立评审代理或用户要求暂停就停下说明；不自行恢复；连续两轮未通过且没有实质进展按暂停处理。
- 把通用技能写成 DSH 专用或指定某个 agent/工具 → 正文只写角色能力与执行条件，不写具体 agent 名、模型、供应商、`subagent`/`fork` 工具名或宿主参数替换；验证时检索新技能、README、脚本、测试中的这些绑定，发现就改掉。当前环境不能提供独立评审执行者时暂停，不固定要求某个 agent。
- 选择脚本与技能文字各说各话，或脚本误把错误/旧版当候选 → 选择行为以 1.5 的输出契约为准并配 unittest；默认对无效 TICKET/链接/目标文件（包括当前计划在工作区缺失或已删除）报错（exit 1、stdout 空）而不是少候选，只看当前计划、只按 1.5 的 HEAD 树条目直接比较工作区最终状态（不读 index、不以 diff 路径列表判）；技能开头只运行脚本并遵守 0/1/2 退出，不复制一套手工挑选逻辑。
- 默认候选若仍按 diff 路径并集判定 → 暂存删除后在工区写回同一字节会被误判为候选（`git diff HEAD`/`git ls-files` 仍含该路径）。→ 按 1.5 直接比较 HEAD 树条目：无条目即候选，有则比较类型、执行位、Git clean 后 blob 或链接目标；仅 index 或 mtime 不同不算。
- 用 `git diff`/`git status` 判断候选会悄悄刷新 `.git/index` 的 stat cache，`GIT_OPTIONAL_LOCKS=0` 也不可靠 → 选择器只用 `git ls-tree`、`git cat-file`、`git check-attr`、只读 `git config` 与不带 `-w` 的 `git hash-object`，`hash-object` 前按 1.5 用 check-attr 与有效配置检查拒绝 filter 驱动，所有 Git 调用设 `GIT_NO_LAZY_FETCH=1`；测试在触碰旧 mtime 后、运行前后直接比对 `.git/index` 的 SHA-256 与仓库（含 `.git`）快照，不能先跑 git 再取基线。
- Windows 下把 `-p 'test_select_plan.py'` 当同一条命令在 cmd.exe 执行，单引号会保留而找不到测试 → 计划和验收明确在 PowerShell 用 `-p "test_select_plan.py"`，不声称 cmd.exe 支持。
- stdout 终止换行跨平台不同：直接比较完整原始 stdout 会误报 → 1.5 与验收 16 统一为去掉末尾一个 LF 或 CRLF 后比较路径字节，不比较终止换行。
- 帮助与 TARGET、未知选项同现时各实现结果不一致 → 1.5 规定 argv 任一位置出现 `-h` 或 `--help` 即输出用法并 exit 0，其余参数不再检查；无帮助时才校验未知选项、多余参数并 exit 1、stdout 空；测试覆盖 `-h`、`VZS-36 --help`、`--help VZS-36` 与 help 同未知选项。
- `scripts/AGENTS.md` 指向 `SKILL.md` 的 1.5，但 SKILL 没有编号 1.5 的小节或未承载共同契约 → 1.1、1.3、步骤 2 明确要求单列标题为 `### 1.5 计划选择脚本` 小节并写全行为契约；验收 20 核对它存在且与 1.5、测试、AGENTS 一致。
- 把给维护者的脚本约定写进技能执行规则 → `scripts/AGENTS.md` 只给维护脚本的人看，`SKILL.md` 不引用、不读取、不依赖它；1.1、1.3、1.7、步骤与验收均核对不出现引用。
- 多种语言实现逐渐分叉，某个实现漏了分支或退出码不同 → 行为契约只以 1.5 为准，用同一套真实 Git 临时仓库用例逐个驱动所有可用实现，比较退出码、成功 stdout 去掉末尾一个 LF 或 CRLF 后的路径字节与失败 stdout 空、必需的 stderr 语义；帮助文本只按字段核对，不要求跨实现逐字相同；`.bat` 只转发 PowerShell，不再写第五份解析逻辑；只要有可用实现失败就不验收通过，不以 Python 通过代替全部；修改时须按 `scripts/AGENTS.md` 同次更新全部实现、测试与文档。当前本机没有 PowerShell 与 Windows 命令环境，验收不可把未跑当通过。
- Bash 3.2、Windows PowerShell 5.1 等旧版本缺新语法或编码不兼容 → Bash 不用关联数组 / mapfile 等 4+ 特性，用当前 bash 3.2 实跑；PowerShell 避免 PS7-only 语法，源文件用 UTF-8 BOM 保证 5.1 正确解析，并把 `[Console]::OutputEncoding` 与 `$OutputEncoding` 设为 UTF-8（测试按 UTF-8 解码）；Windows `.bat` 用 `%~dp0` 绝对定位 `.ps1` 并透传 `%*` 与 `$LASTEXITCODE` 对应的退出码；可用时在对应运行时跑同一测试。
- Windows 默认执行策略会拦截直接运行的 `.ps1`，且 venv 路径与 POSIX 不同 → README 与验收按平台给出可用调用；Windows 直调 `.ps1` 时加 `-NoProfile -ExecutionPolicy Bypass -File` 或推荐 `.bat`；Python 分别列 `.venv/bin/python` 与 `.venv\Scripts\python.exe`/`python`；测试用 `sys.executable` 与平台参数；本机无 Windows/PowerShell，验收未实机跑就明确记为未验证。
- 某台机器只有一种可用运行时 → 技能与 README 列出所有入口及调用例子，让执行者选当前可用的一个；任一实现的结果都按 1.5 输出契约解释，不要求安装特定语言；若一个都不可用才说明无法选择并停下，不自行猜计划。
- README 与 SKILL 漂移、变成第二套规则或写成开发经过 → README 只按 1.6 的四类信息面向使用者概述，流程与退出规则逐项对照 SKILL，并列出五种选择脚本调用；SKILL 是规则来源，README 不新增例外。验收读 SKILL、README 与 `scripts/AGENTS.md` 并核对默认/显式选择、各脚本退出码、只读与通过门槛一致。
- 后来只改某一个 `select_plan.*`，忘记同步其他语言、测试或文档（或新增实现不更新清单） → 在 `scripts/AGENTS.md` 写死完整触发：修改任一 `select_plan.*`（含行为等价重构）或选择契约、测试、README 的脚本用法，都须同次检查并同步四份独立实现、`.bat` 入口、测试、SKILL 与 README，不得以未改变输出或仅文档修改为由只改一处；写明范围与改动后逐项验证；验收 #19 核对内容和 README 指引；交付与汇报保留它。
- 代码模式仍借 `git diff HEAD`/`git status` 定义改动，会把 `git rm --cached` 后写回同内容误报为删除或新增；它们还会运行外部 clean filter 并可能刷新 index → 固定输入只由 HEAD 树与工作区实际状态逐路径比较，`W` 的 P 不并入 index-only 路径；不调用 status/diff 取对象；验证层保留的 status/diff 检查必须带 `git --no-optional-locks`，只避免刷新 index，不阻止 clean filter，也不能当判据。
- `git hash-object --path` 会执行仓库外部 clean/process filter 或 LFS helper 写文件 → 调用前按 1.5 用只读 `git check-attr -z filter -- <P>` 取完整 info（包括空字符串）作候选名，并只读查有效配置 `filter.<n>.clean`/`.process`；存在（含 set/unset/unspecified 字面名或空字符串）或无法确认就 exit 1 不执行；只允许内建 text/eol、working-tree-encoding 等转换；测试用会写 sentinel 的外部 filter（含字面名或空字符串）证明 sentinel 不存在、仓库快照不变；若要支持任意 filter 必须另行向用户明确重定只读契约。
- 部分克隆/promisor 读缺少的实际所需对象会懒取并写 `.git/objects` → 所有 Git 调用设 `GIT_NO_LAZY_FETCH=1`，缺实际读取对象时选择器 exit 1、代码评审暂停，不访问网络；仅缺未被读取的 HEAD 普通文件 blob 不要求失败；对象已本地物化仍可用；测试用真实 promisor 临时库直接比较对象文件。

## 待确认事项

- 计划内容无待确认。用户此前暂停第 2 轮复核，随后继续要求按 plan-review-loop 评审；第 7 轮对 PLAN-10 的独立评审与复核均返回“需修订”，本版 PLAN-11 按 F7-1、F7-2、F7-3、F7-4、F7-5、F7-6、A7-1 逐条核实修订。写入后按流程换两名全新独立评审代理评 PLAN-11；是否开始实现仍等用户另行明确指令。
- `scripts/AGENTS.md` 的约定按用户澄清放在技能脚本目录，不改仓库根 AGENTS；它只约束后续脚本维护，不改变用户已定的行为契约。
- 入口按用户给出的最新约定：`/loop-review plan` 默认审核未提交的最新 ticket 计划，多个 ticket 退出，显式指定 ticket 的 plan 不看是否未提交；默认自动选择只覆盖 ticket，里程碑需显式给出计划路径。代码模式仍不包含 PR、提交范围或路径过滤入口。
- 按用户要求 `plan-review-loop` 不再提供，只剩 `loop-review`；选择脚本提供 Python、Node.js、Bash、PowerShell 与 Windows `.bat` 入口，是否实际运行过某一实现取决于实施时的运行时。
