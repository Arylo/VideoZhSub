# VZS-36 循环评审技能支持计划与代码

- 状态：Ready to Release
- 目标版本：未排期
- 当前计划：[PLAN-21](plan/PLAN-21.md)

## 背景

现有 `.agents/skills/plan-review-loop/SKILL.md` 只针对工单或里程碑计划：每版由一名全新、独立、只读的评审代理评审，再由另一名同类评审代理复核，作者按证据处置、修订后重审，直到同一版双通过。用户要求同一套循环评审也能用于代码 review，并明确入口：`/loop-review plan` 循环审核计划，`/loop-review code` 循环审核当前修改的代码。用户还约定：默认 `/loop-review plan` 审核未提交的最新 plan，未提交的 plan 只在一个 ticket 时继续，有多个 ticket 就退出，除非指定评哪个 ticket 的 plan；指定的 ticket 不要求其计划是否未提交。用户又要求新增一个专门判断要评审哪份 plan 的脚本，并明确 `loop-review` 不能固定要求用哪个 agent，要作为不绑定具体评审 agent 的通用 skill；新技能还要有自己的 README，描述用法、流程、背景及原因。用户随后要求选择脚本除 Python 外再提供 JS、Bash、PowerShell 或 bat 版本，尽量覆盖多平台多语言；并明确不再保留 `plan-review-loop` 技能。最新补充要求在技能脚本目录新增 `AGENTS.md`，约定 `select_plan.*` 脚本后续必须同步修改全部实现、测试与相关文档；用户并明确 `SKILL.md` 不引用、不读取、不依赖 `scripts/AGENTS.md`，它只供维护脚本的人阅读。第 6 轮评审与复核进一步要求：代码模式对象改由 HEAD 树与工作区最终状态逐路径比较（不以 `git diff HEAD`/`git status` 为判据，`W` 的路径集合取 HEAD 全路径与工作区实际存在的 index/未追踪路径之并）；`hash-object` 前检查并拒绝外部 filter 驱动；所有 Git 调用禁用部分克隆懒取。为提交 PLAN-10，用户于 2026-12-30 01:47 明确允许修复 `.agents/skills/ticket_core.py` 的计划编号排序缺陷（按整数排序后校验连续性），只服务计划提交，不属于 loop-review 功能。第 7 轮评审与复核对 PLAN-10 均返回“需修订”（F7-1..6、A7-1），上一版 PLAN-11 据此修订：修正 `check-attr` 属性名与参数顺序；HEAD 普通文件在任何类型/执行位分支之前以 `<info>` 为候选驱动名查有效 Git 配置中的 `filter.<n>.clean`/`.process`，不能凭 `set`/`unset`/`unspecified` 字面值放行；明确裸 `--` 属未知选项（exit 1）；缺对象限定为实际操作读取的对象；按当前快照把已暂存的 `ticket_core.py` 一行修复列为第 12 个修改路径并须保留。 第 8 轮评审与复核对 PLAN-11 均返回“需修订”（F8-1、F8-2、A8-1）。本版 PLAN-12 据此修订：把摘要、步骤 13 的验证条目、步骤 14、验收 12、相关风险中的过时快照改为真实状态——index 的 15 项不含未追踪的 PLAN-11，`docs/tickets/README.md` 为 `MM`、`TICKET.md` 为 `AM`，旧技能仍在工作区（`A ` 非 `AD`）；补充提交前须由用户明确决定暂存最新 TICKET、工单列表与 PLAN-11/PLAN-12 并保留已暂存的 `ticket_core.py` 修复。1.5 明确完整 `<info>`（包括空字符串）也是候选驱动名，须查询 `git config --get filter..clean`/`filter..process`；存在或无法确认就 exit 1，不执行 hash-object；测试与验收加入空字符串 sentinel 用例。 用户随后同意对 PLAN-12 收口：不新增功能范围，但把评审收敛规则写入合同——默认最多三轮；只有阻断/重要问题阻塞，次要问题只记录；评审员通过才派复核员复核同一版；后续轮次聚焦未解决项与回归；三轮未过就停下汇报，不自动开第四轮。

用户随后进一步澄清：首轮必须由多名独立评审员从不同角度并行评审，首轮评审员人数由本轮待评审文件需要覆盖的不同评审角度数决定：每个评审角度 1 名，且首轮至少 2 名；同一角度不得重复派员，不得由一人兼任多个角度。作者在首轮列出待评审文件，并根据文件内容、目标与风险确定需要覆盖的不同评审角度及依据；确有必要的角度不足 2 个时，按可独立评审的职责再拆分至至少 2 个并记录依据；再给每名评审员分配一个与其他首轮评审员不同的评审角度并记录依据。第 2 轮起每轮固定 1 名全新、独立、只读评审员，不再按文件增加多名。首轮同一轮 k 名全新、独立、只读评审员并行评审同一完整版且互不可见；每人只使用自己的评审角度；每人报告自己确认的全部阻断/重要问题及可核验证据，不能只报一条就结束；作者合并去重并逐条处置，不按多数票；任一评审员有未解决阻断/重要即需修订，全体通过后才由另一名未参与本轮评审的全新独立复核员复核；同一轮多人合起来只算一轮，最多三轮不变；无法为每个需要覆盖的角度各提供 1 名、首轮至少 2 名且角度互不相同的独立评审执行者时暂停，不用一人或作者自评代替。

用户随后明确要求按最新计划修正 skill；作者据此按 PLAN-20 修改了 `.agents/skills/loop-review/SKILL.md` 与 `README.md`。对 PLAN-20 的首轮 3 名独立评审员均给出「需修订」，作者核实后全部采纳并提交 PLAN-21：明确首轮人数的硬下限、结论与发现等级一致及作者不采纳阻断或重要时暂停请用户裁决、补齐 README 必含要点与复核职责，并修正过时验收快照。PLAN-21 只修订计划与工单，不再次改动交付文件。

## 目标

将计划评审循环泛化为跨宿主、跨代理通用的 `loop-review` 技能：`/loop-review plan` 循环评审一份计划，由同一行为约定的多语言选择脚本决定目标——默认只选未提交的 ticket 当前计划，候选 ticket 恰好一个才评，零个或多个都退出；指定 ticket 或计划路径时直接取目标，不看是否未提交；`/loop-review code` 循环评审当前工作区未提交的代码改动。两种对象共用独立评审、独立复核、作者处置和同一版双通过的规则，评审执行者由当前环境按角色与独立上下文要求提供，技能不指定具体 agent、模型或工具。计划选择脚本提供 Python、Node.js、Bash、PowerShell 与 Windows `.bat` 入口，按当前可用运行时调用；不再保留 `plan-review-loop` 旧入口。代码模式默认只读，只有用户明确要求时作者才修改代码并重新评审。新技能自带面向使用者的 README，说明背景及原因、用法与流程；脚本目录还带一份 `AGENTS.md`，记录这些选择脚本的同步维护约定，但 `SKILL.md` 不引用、不读取、不依赖它。代码模式对象由 HEAD 树与工作区最终状态逐路径比较固定；选择脚本在调用 `hash-object` 前按 `git check-attr -z filter -- <P>` 的完整 info（包括空字符串）作候选驱动名，查有效 `filter.<n>.clean`/`.process` 配置（n 为空字符串时即 `filter..clean`/`filter..process`）；存在或无法确认即拒绝（不能凭 `set`/`unset`/`unspecified` 字面值放行，也不能因 info 为空跳过查询），且 HEAD 普通文件在任何类型/执行位分支之前检查。所有 Git 调用以 `GIT_NO_LAZY_FETCH=1` 禁止部分克隆懒取，缺少实际读取对象时失败，保证只读。 评审循环首轮由多名独立评审员从不同角度并行评审，人数由本轮待评审文件需要覆盖的不同评审角度数决定（每个角度 1 名、至少 2 名），第 2 轮起每轮固定 1 名；规则见验收标准；默认最多三轮：有未解决阻断/重要或复核员“需修订”时不通过，全部评审通过后才由另一名全新独立复核员复核同一版，三轮未双通过就停下汇报，不自动续轮。评审员结论必须与发现等级一致：没有其确认的阻断或重要只能判「通过」；作者采纳或部分采纳阻断或重要即需修订，不采纳须给可核验反证并暂停请用户裁决，不得改写评审员结论。每角度 1 名、首轮至少 2 名、同一角度不重复且一人不兼任多个角度是硬下限，用户提出人数或预算限制时也只能在不低于该下限的前提下调整，要求首轮 1 名时按需求改变暂停确认。

## 预期范围

### 包含

- 新增 `.agents/skills/loop-review/SKILL.md`：宿主无关的公共循环规则、计划模式与代码模式。
- 新增 `.agents/skills/loop-review/README.md`：面向使用者说明背景及原因、用法、流程、两种模式差异与边界，并指向脚本维护约定。
- 新增 `.agents/skills/loop-review/scripts/AGENTS.md`：按用户澄清放在脚本目录，约定后续更改任一 `select_plan.*` 或选择契约、测试、README 时，所有语言的实现与文档必须同步修改；不写第二套规则。
- 新增计划选择脚本 `.agents/skills/loop-review/scripts/select_plan.py`、`select_plan.js`、`select_plan.sh`、`select_plan.ps1` 与 Windows 入口 `select_plan.bat`：同一行为契约，覆盖默认与显式计划目标、退出码、只读和多平台运行。
- 新增 `.agents/skills/loop-review/tests/test_select_plan.py`：在临时 Git 仓库对每个可用实现跑同一套选择规则、日志/输出、无效输入与只读测试。
- 删除 `.agents/skills/plan-review-loop/SKILL.md` 及空目录，不保留兼容入口。
- 同步 `README.md` 的技能索引。
- 首轮按需要覆盖的不同评审角度数决定人数：更新 `loop-review` 的 SKILL 与 README 的共同规则、流程与说明，明确作者在首轮列出待评审文件，并根据其内容、目标与风险确定需要覆盖的不同评审角度及依据，首轮评审员人数等于不同评审角度数（每个角度 1 名、至少 2 名），同一角度不重复派员、不得由一人兼任多个角度；每名评审员只使用一个与其他首轮评审员不同的评审角度；第 2 轮起每轮固定 1 名全新独立评审员；同一轮 `k` 名互不可见独立评审员读同一完整版；汇总/全票通过、无法按角度凑齐时暂停和轮次计数；人数随不同评审角度数确定，不按文件类别固定人数、后续不再按文件增加多名；每角度 1 名、首轮至少 2 名、同一角度不重复且一人不兼任多个角度是硬下限，用户人数或预算不得突破；不改变选择脚本契约与实现。

### 不包含

- 不改现有业务源码、既有测试或运行环境；不修改现有 ticket/milestone CLI。唯一例外是用户 2026-12-30 01:47 明确允许的 `.agents/skills/ticket_core.py` 计划编号按数字排序修复（不改其他 CLI 行为）。
- 不设计特定宿主的界面按钮或插件，不新增、不固定任何具体评审 agent、模型或供应商。
- 不新增 PR、提交范围等代码评审入口；代码模式只评审当前工作区相对 HEAD 的未提交改动。
- 不自动暂存、提交、推送、合并，也不修改工单状态。

## 验收标准

- `/loop-review plan` 与 `/loop-review code` 分别进入计划模式与代码模式，共用同一套独立评审、独立复核、作者处置与通过门槛；技能不绑定 DSH 或其他特定宿主、agent、模型、供应商或子代理工具，只要求每轮提供全新、上下文独立且只读的评审代理，不能提供时暂停。
- 计划模式保留原计划评审循环的边界与流程；选择脚本实现默认入口：给每个 ticket 读取工作区 `TICKET.md` 的 `当前计划`，只有该当前计划的工作区最终状态与 HEAD 树条目不同才计为候选：无 HEAD 条目（含被忽略的新文件）即候选；有 HEAD 条目时：若 HEAD 条目是普通文件，先在任何类型/执行位分支之前运行 `git check-attr -z filter -- <P>`，取返回的完整 <info>（包括空字符串）作为候选驱动名 n，只读查询有效 Git 配置是否存在 `filter.<n>.clean` 或 `filter.<n>.process`（n 为空字符串时即 `filter..clean` / `filter..process`）；存在、无法确认或查询失败就 exit 1、stdout 空、不执行 hash-object（不能凭 `set`/`unset`/`unspecified` 字面值视为无驱动，也不能因 info 为空跳过查询）；确认没有有效配置后，再比较类型/执行位；普通文件用不带 `-w` 的 `git hash-object --path=<P> -- <P>` 按 Git 内建 clean 过滤后的 blob 对象 ID 比较，符号链接比较目标原始字节；所有 Git 调用设 `GIT_NO_LAZY_FETCH=1`，缺少当前操作实际读取的对象（如 HEAD commit/tree、符号链接目标 blob）时失败、不懒取，仅缺未被读取的 HEAD 普通文件 blob 不要求失败；仅 index 差异或仅 mtime/stat 不同而最终状态相同不算，不得用 `git diff`/`git status`/`git ls-files` 的路径列表判定。当前计划目标文件在工作区缺失或已删除时报错 exit 1、stdout 空，不当成候选少一个；候选 ticket 恰好一个才评，零个或多个都退出不评（0 个 exit 1，多个 exit 2 并列出候选、提示指定）；显式 ticket 或计划路径直接评审目标，不要求未提交也不受其他 ticket 影响。
- 选择脚本提供 Python、Node.js、Bash、PowerShell 与 Windows `.bat` 五种可运行入口；前四者独立遵守同一行为契约，`.bat` 只转发给同目录 PowerShell 并透传退出码。它们只读、不写缓存、文件或 `.git/index`、不依赖第三方包（Python 实现只用标准库，不导入 `ticket_core` 或任何第三方包），不以 `GIT_OPTIONAL_LOCKS=0` 代替只读设计；成功、无候选、多候选与错误的输出/退出码一致；argv 任一位置出现 `-h` 或 `--help` 时打印含用法与退出码含义的帮助并 exit 0、不再检查其他参数，未出现时未知选项/多余参数 exit 1、stdout 空；裸 `--` 与 `-- VZS-36` 都属未知选项（不当选项终止符；除帮助外任何以 `-` 开头的参数都未知）；测试对当前可用实现逐项验证，非帮助用例比较退出码、成功 stdout 去掉末尾一个 LF 或 CRLF 后的路径字节与失败 stdout 空，stderr 只断言语义，帮助文本不逐字比较，只断言 exit 0、stdout 非空且含用法与退出码含义；所有实现调用 Git 时设 `GIT_NO_LAZY_FETCH=1`，调用 `hash-object` 前在任何类型/执行位分支之前按 1.5 以 check-attr 的完整 info（包括空字符串）为候选名查有效 Git 配置（n 为空字符串时为 `filter..clean`/`filter..process`），存在或无法确认就 exit 1、不执行（`set`/`unset`/`unspecified` 字面值不能放行，空 info 也不能跳过）；缺实际读取对象时明确失败；没有运行时只允许 skip 并汇报未验证。
- 选择脚本为只读工具，有清楚的成功输出、错误退出与 unittest 覆盖，是技能判定默认/显式 plan 目标的唯一来源。
- 选择脚本只读性可复核：默认选择只用 `git ls-tree`、`git cat-file`、`git check-attr` 与不带 `-w` 的 `git hash-object` 等只读 plumbing，不调用 `git diff`/`git status`/`git ls-files`；`hash-object` 前按 1.5 处理有效 filter 配置：HEAD 普通文件先于类型/执行位分支，以 check-attr 的完整 info（包括空字符串）为候选名查有效 `filter.<n>.clean`/`.process`（空字符串时为 `filter..clean`/`filter..process`），存在或无法确认就 exit 1、stdout 空、stderr 给原因，不执行外部 clean/process filter；不能凭 info 为 `set`/`unset`/`unspecified` 字面值放行，也不能因 info 为空跳过查询；所有 Git 调用设 `GIT_NO_LAZY_FETCH=1`，缺少实际读取的对象时 exit 1、stdout 空，不懒取不新增对象（仅缺未被读取的 HEAD 普通文件 blob 不要求失败）；调用前后由文件系统直接记录 `.git/index` 字节 SHA-256 与仓库（含 `.git`）全部文件的路径和内容哈希，必须完全一致、无新增/缺失/改写；测试覆盖内容干净但 mtime 早于 index 记录（stat 过期）、`git rm --cached` 后写回相同字节、clean 过滤、会写 sentinel 的外部 filter（含空字符串驱动名）不执行、部分克隆缺对象不懒取、执行位与符号链接变化、被忽略的新计划等，并断言 `.git/index` 与仓库快照不变。Windows 的 unittest 命令在 PowerShell 中用 `-p "test_select_plan.py"`。
- 代码模式以 HEAD 树与工作区最终状态逐路径比较得到的全部未提交改动为对象：HEAD 有而工作区缺=删除，HEAD 无而工作区有=新增并给完整内容，两侧有但类型/执行位/原始字节不同=修改；`git diff HEAD`/`git status` 不作判据，`git rm --cached` 后写回同内容不算删除新增；`W` 的 P 由 HEAD 全路径与工作区实际存在的 index/非忽略未追踪路径之并构成，index-only AD 不并入；版本可固定、可重算；修订后的评审按首轮按角度多名、第 2 轮起每轮 1 名的规则进行，须由全新、独立、只读的评审执行者完成，不能以作者自评或同上下文角色扮演代替。
- 代码模式固定输入不依赖 `git diff HEAD`/`git status`（它们会执行外部 clean filter，并可能刷新 index；验证层仍用的 status/diff 检查统一带 `--no-optional-locks`，只防 index 刷新不防 filter）；固定输入由 HEAD 树与工作区逐路径比较得出，含新增/修改的完整内容与删除的 HEAD blob；所有读 Git 对象调用设 `GIT_NO_LAZY_FETCH=1`，缺少实际读取的对象时暂停（仅缺未被读取的 HEAD 普通文件 blob 不要求失败），不懒取。
- 代码模式默认只读；修改代码须用户明确要求，且不得自动暂存、提交或推送。
- 新技能 README 讲清背景及原因（为何需要独立评审、复核和泛化到代码）、用法（两个入口、plan 默认与显式选择、五种选择脚本入口及退出含义，按平台给出 Windows 可用的 Python 路径与 PowerShell 执行策略调用）、流程（固定输入、评审、复核、作者处置、修订重审、同一版双通过、暂停）以及两种模式的差异与边界；与 SKILL 不矛盾，不写成开发经过，不绑定具体 agent，不再提旧入口；文件指引提到 `scripts/AGENTS.md` 维护约定；并说明有效 `filter` 配置驱动（包括空字符串与 `set`/`unset`/`unspecified` 等字面名）或部分克隆缺少实际读取对象时会明确拒绝，不执行外部 filter、不懒取（仅缺未被读取的普通文件 blob 不要求失败）。
- 脚本目录有 `AGENTS.md`：写明其适用范围；修改任一 `select_plan.*`（包括行为等价的重构、注释或格式改动），或选择契约、测试、README 的脚本用法时，都须在同一次改动中检查并同步四份独立实现、`.bat` 入口、测试、`SKILL.md` 与 `README.md`，不得以未改变输出或仅文档修改为由只改一处；写明唯一规范是 `SKILL.md` 的 1.5、测试只是可执行验证；新增或删除入口要更新清单和调用说明、改动后逐实现验证、保持只读与平台限制；它不复制第二套规则，并与 README/SKILL 一致；`SKILL.md` 的计划模式内应有标题为 `### 1.5 计划选择脚本` 的小节载明共同行为契约，且 `SKILL.md` 不引用、不读取、不依赖 `scripts/AGENTS.md`。
- `plan-review-loop` 已删除且 README 不再有旧入口或旧链接；根 README 索引、技能正文与实现一致。
- 计划和工单中的工作区快照必须注明取数时点，历史轮次快照留在各自计划或评论，不作当前验收。PLAN-21 写入前 `git status --porcelain=v1 -uall` 为 33 项，`git diff --cached --name-only` 为 33 项，`git diff --name-only` 为空（33 项都在 index，含 `ticket_core.py` 的 `plan_numbers.sort()` 一行修复）；写入 PLAN-21 后工作区为 34 项，新增的是未追踪的 `PLAN-21.md`，index 仍为 33 项；此后具体状态以命令实查为准。不把旧版 PLAN-11/PLAN-12 的 15/16 项、`MM`/`AM`、旧技能暂存状态等历史快照套作当前验收；不自动 `git add` 或提交，暂存或提交由用户明确决定。

- 评审循环有收敛门槛，按“首轮多名、人数由需要覆盖的不同评审角度数决定、每人用不同角度”的方案执行：首轮开始前作者列出待评审文件（计划模式：当前计划、关联 TICKET 及计划直接依赖的规则、源码与示例；代码模式：全部未提交改动文件），并根据其内容、目标与风险确定需要覆盖的不同评审角度及依据（可采用目标与范围完整性、仓库事实与可执行性、风险边界与反例等，可按待评审内容细分或增补，不得重复）。首轮评审员人数等于不同评审角度数（每个角度 1 名、至少 2 名；必要且可区分的角度不足 2 时，按可独立评审的职责再拆分至至少 2 个并记录依据），同一角度不得重复派员、不得由一人兼任多个角度。作者为每人分配一个与其他首轮评审员不同的评审角度，并在本轮输入中记录待评审文件、人数、各人角度及依据；人数随角度数确定，但每角度 1 名、首轮至少 2 名、不重复不兼任是硬下限，用户提出人数或预算限制时也只能在不低于该下限的前提下调整，用户要求首轮 1 名按需求改变暂停确认，不得自行降为 1 名。首轮 k 名全新、独立、只读评审员都读同一份完整当前版、互不可见、不得参考其他评审员的发现或结论；每名评审员只使用自己的角度，不得兼任多个角度；角度是分工重点，不限制跨角度发现。每人报告自己确认的全部阻断/重要问题及可核验证据，不报一条就结束、不为凑数制造问题；评审员结论必须与发现等级一致：只有存在至少一条其确认的阻断/重要问题才可判「需修订」，没有则必须判「通过」并只记录次要/未验证项。作者合并去重、逐条按证据采纳/部分采纳/不采纳、不按多数票；对阻断/重要发现采纳或部分采纳，本轮即需修订；不采纳阻断/重要发现须给可核验反证并暂停请用户裁决，不得自行判通过或派复核员；评审员结论与发现等级不一致时也暂停说明，作者不得改写评审员结论。只有同轮全体评审员结论均为「通过」（可附次要/未验证记录）后，才由另一名未参与本轮评审的全新、独立、只读复核员复核同版汇总报告；复核员须独立阅读当前版，逐条判断本轮全部发现是否成立、核对严重度、核对作者处置且未遗漏未解决的阻断/重要；复核员「需修订」同样本轮未通过并进入修订流程。同轮多人合计只算一轮，默认最多三轮，提前通过即停，用户明确要求延长才继续；第 2 轮起每轮固定 1 名全新、独立、只读评审员、聚焦未解决项与回归、不重做已确认且未改动细节，除每轮自包含输入（当前对象、用户请求、规则、本轮待评审文件）外，只额外给上一轮未解决的发现编号、作者处置与简短版本差异，不给历史计划、报告或草稿；只有阻断/重要阻塞，次要只记录、不单独触发新版；三轮用尽仍未同版双通过就停下汇报，不自动第四轮。无法为每个需要覆盖的角度各提供 1 名符合全新、独立、只读且角度互不相同的评审执行者（首轮至少 2 名）时首轮暂停并说明，不得降为 1 名或作者自评；评审员、复核员不绑定具体 agent、模型或宿主，全程只读；SKILL 完整规定上述规则，README 必含其中核心要点（含无法提供时暂停、不得降为 1 名、后续每轮独立只读等）且与 SKILL 一致，不要求逐条复制。

## 关联

- `.agents/skills/loop-review/SKILL.md`
- `.agents/skills/loop-review/README.md`
- `.agents/skills/loop-review/scripts/AGENTS.md`
- `.agents/skills/loop-review/scripts/select_plan.py`
- `.agents/skills/loop-review/scripts/select_plan.js`
- `.agents/skills/loop-review/scripts/select_plan.sh`
- `.agents/skills/loop-review/scripts/select_plan.ps1`
- `.agents/skills/loop-review/scripts/select_plan.bat`
- `.agents/skills/loop-review/tests/test_select_plan.py`
- `README.md`
- `.agents/docs/rules/AGENTS.md`

## Comments

### deepseek-flash@DSH 2026-12-30T00:06:55+08:00

基于 intergration/v0.2.0@bbca71（tree dd7764）

创建依据：用户要求对 loop-review 泛化方案做独立评审循环；先建工单并起草计划作为评审输入，不开始实现

### deepseek-flash@DSH 2026-12-30T00:07:55+08:00

基于 intergration/v0.2.0@bbca71（tree dd7764）

新增当前计划：[PLAN-1](plan/PLAN-1.md)。

### deepseek-flash@DSH 2026-12-30T00:14:52+08:00

基于 intergration/v0.2.0@bbca71（tree dd7764）

新增当前计划：[PLAN-2](plan/PLAN-2.md)，替代 [PLAN-1](plan/PLAN-1.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-30T00:23:03+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

更新工单正文。

按用户明确入口约定更新目标与验收：以 /loop-review plan 评审计划、/loop-review code 评审当前未提交代码改动；不新增 PR 或提交范围入口。

### deepseek-flash@DSH 2026-12-30T00:23:52+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

新增当前计划：[PLAN-3](plan/PLAN-3.md)，替代 [PLAN-2](plan/PLAN-2.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-30T00:34:21+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

更新工单正文。

按用户补充约定更新工单：默认 /loop-review plan 的选择规则与选择脚本，/loop-review code 只评审当前未提交改动；泛化为不绑定具体 agent 的通用 skill，并自带说明背景、用法与流程的 README。

### deepseek-flash@DSH 2026-12-30T00:34:22+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

新增当前计划：[PLAN-4](plan/PLAN-4.md)，替代 [PLAN-3](plan/PLAN-3.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-30T00:42:42+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

更新工单正文。

按用户补充：选择脚本扩展为 Python、Node.js、Bash、PowerShell 与 Windows .bat；删除 plan-review-loop 旧入口

### deepseek-flash@DSH 2026-12-30T00:42:45+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

新增当前计划：[PLAN-5](plan/PLAN-5.md)，替代 [PLAN-4](plan/PLAN-4.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-30T01:00:23+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

更新工单正文。

按用户补充在 loop-review 的脚本目录增加 AGENTS.md 维护约定：后续修改任一 select_plan.* 或选择契约、测试、文档时必须同步全部多语言实现；更新工单的目标、范围、验收与关联路径。

### deepseek-flash@DSH 2026-12-30T01:00:23+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

新增当前计划：[PLAN-6](plan/PLAN-6.md)，替代 [PLAN-5](plan/PLAN-5.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-30T01:11:15+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

更新工单正文。

按第 3 轮评审与复核发现（F3-1..F3-5、A3-1）修订验收：选择脚本只用标准库、不导入 ticket_core；README 按平台给 Windows 调用；AGENTS 的同步约定覆盖任一 select_plan.* 与契约、测试、README 的用法变化。

### deepseek-flash@DSH 2026-12-30T01:11:21+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

新增当前计划：[PLAN-7](plan/PLAN-7.md)，替代 [PLAN-6](plan/PLAN-6.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-30T01:19:37+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

更新工单正文。

按第 4 轮评审与复核发现（F4-1..F4-3、A4-1）与用户补充修订工单验收：SKILL.md 计划模式内设编号 1.5 的「计划选择脚本」小节承载选择契约，且 SKILL 不引用 scripts/AGENTS.md；缺失或删除的当前计划报错而非少候选；-h/--help 任意位置优先，帮助文本不逐字比较。

### deepseek-flash@DSH 2026-12-30T01:19:39+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

新增当前计划：[PLAN-8](plan/PLAN-8.md)，替代 [PLAN-7](plan/PLAN-7.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-30T01:33:00+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

更新工单正文。

按第 5 轮评审与复核发现（F5-1..F5-4）修订：默认计划选择改为直接比较 HEAD 树条目（类型、执行位、Git clean 后 blob、符号链接目标），不再按 diff 路径并集；选择器不得调用会刷新 .git/index 的命令，测试直接比较 .git/index 与仓库内容快照；补充 Windows PowerShell 命令与跨实现 stdout 去尾换行的比较口径。

### deepseek-flash@DSH 2026-12-30T01:33:00+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

新增当前计划：[PLAN-9](plan/PLAN-9.md)，替代 [PLAN-8](plan/PLAN-8.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-30T01:45:29+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

更新工单正文。

按第 6 轮评审与复核（F6-1、F6-2、F6-3、A6-1、A6-2）修订：代码对象改由 HEAD 树与工作区最终状态逐路径比较，W 的路径集合剔除 index-only 路径；hash-object 前检查并拒绝外部 filter 驱动，所有 Git 调用禁用部分克隆懒取；更新 PowerShell 输出编码、验收与测试。

### deepseek-flash@DSH 2026-12-30T01:47:41+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

新增当前计划：[PLAN-10](plan/PLAN-10.md)，替代 [PLAN-9](plan/PLAN-9.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-30T01:47:49+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

更新工单正文。

记录用户授权例外：为提交 PLAN-10，允许修复 ticket_core 的计划编号排序（按数字）；不改 loop-review 的范围与其余验收。

### deepseek-flash@DSH 2026-12-30T02:00:14+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

更新工单正文。

按第 7 轮评审 F7-1..6 与复核 A7-1 修订 PLAN-11：修正 filter 查询/配置判定与检查顺序、-- 与缺对象边界；补入已授权的 ticket_core.py 第 12 路径快照。

### deepseek-flash@DSH 2026-12-30T02:00:14+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

新增当前计划：[PLAN-11](plan/PLAN-11.md)，替代 [PLAN-10](plan/PLAN-10.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-30T02:09:31+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

更新工单正文。

按第 8 轮评审与复核修订 PLAN-12：采纳 F8-1/F8-2/A8-1，改正 15/16 项暂存快照与暂存决定，明确空字符串 <info> 驱动名的只读检查与 sentinel 测试。

### deepseek-flash@DSH 2026-12-30T02:09:33+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

新增当前计划：[PLAN-12](plan/PLAN-12.md)，替代 [PLAN-11](plan/PLAN-11.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-30T02:18:45+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

更新工单正文。

按用户要求把 PLAN-12 收口为 PLAN-13：不新增功能范围，压缩重复正文；把默认最多三轮评审、只让阻断/重要问题阻塞、评审员通过才复核、后轮聚焦修订与回归、三轮未过即停下汇报写进契约。

### deepseek-flash@DSH 2026-12-30T02:18:47+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

新增当前计划：[PLAN-13](plan/PLAN-13.md)，替代 [PLAN-12](plan/PLAN-12.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-30T02:36:00+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

新增当前计划：[PLAN-14](plan/PLAN-14.md)，替代 [PLAN-13](plan/PLAN-13.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-30T02:48:42+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

更新工单正文。

确认首轮多视角并行评审：默认 3 名（可 2 名）互不可见评审员按三角度同报全部阻断/重要，合并去重、全票通过才复核；首轮合组计一轮，第 2 轮起各 1 名。

### deepseek-flash@DSH 2026-12-30T02:48:44+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

新增当前计划：[PLAN-15](plan/PLAN-15.md)，替代 [PLAN-14](plan/PLAN-14.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-30T02:52:30+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

更新工单正文。

按用户补充：独立评审员人数由每轮待评审文件决定，不固定 3/2 名也不按轮次固定 1 名；作者按文件数量、体量、跨模块程度与风险定 k≥1 并记录依据。

### deepseek-flash@DSH 2026-12-30T02:52:30+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

新增当前计划：[PLAN-16](plan/PLAN-16.md)，替代 [PLAN-15](plan/PLAN-15.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-30T02:53:48+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

更新工单正文。

按用户更正：只有首轮可由该轮待评审文件的数量、范围与风险决定多名独立评审员（k>=1，记录分工与依据）；第 2 轮起每轮固定 1 名全新、独立、只读评审员。同步修订计划验收、步骤与待确认项。

### deepseek-flash@DSH 2026-12-30T02:53:50+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

新增当前计划：[PLAN-17](plan/PLAN-17.md)，替代 [PLAN-16](plan/PLAN-16.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-30T02:57:03+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

更新工单正文。

按用户澄清：首轮必须由多名（至少 2 名）独立评审员从不同角度并行评审，每人只负责一个与其他首轮评审员不同的角度；人数按首轮待评审文件决定并记录依据。第 2 轮起每轮固定 1 名全新、独立、只读评审员。

### deepseek-flash@DSH 2026-12-30T02:57:05+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

新增当前计划：[PLAN-18](plan/PLAN-18.md)，替代 [PLAN-17](plan/PLAN-17.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-30T02:59:28+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

更新工单正文。

按用户澄清更新：首轮评审员人数由待评审文件的类别数决定（每类一名、至少两名、每人角度不同）；第2轮起每轮一名。

### deepseek-flash@DSH 2026-12-30T02:59:28+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

新增当前计划：[PLAN-19](plan/PLAN-19.md)，替代 [PLAN-18](plan/PLAN-18.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-30T03:04:59+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

更新工单正文。

按用户纠错：首轮评审员人数改由本轮待评审文件需要覆盖的不同评审角度数决定；不再按文件类别决定。

### deepseek-flash@DSH 2026-12-30T03:05:00+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

新增当前计划：[PLAN-20](plan/PLAN-20.md)，替代 [PLAN-19](plan/PLAN-19.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-30T03:14:24+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

更新工单正文。

按 PLAN-20 首轮评审的处置更新工单验收：首轮人数硬下限、结论与发现等级一致、复核员职责、暂停口径、README 粒度与及时快照。

### deepseek-flash@DSH 2026-12-30T03:14:24+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

新增当前计划：[PLAN-21](plan/PLAN-21.md)，替代 [PLAN-20](plan/PLAN-20.md)。变化与依据见新计划。

### deepseek-flash@DSH 2026-12-30T03:22:26+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

状态流转：`ToDo` → `Ready to Dev`。

PLAN-21 已定稿；用户指示按最新计划修正 loop-review 的 SKILL 与 README，可以开始实施。

### deepseek-flash@DSH 2026-12-30T03:22:26+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

状态流转：`Ready to Dev` → `In-progress`。

开始按 PLAN-21 实施 loop-review 的 SKILL 与 README 文档修订。

### deepseek-flash@DSH 2026-12-30T03:22:26+08:00

基于 feature/vzs-36-loop-review@bbca71（tree dd7764）

状态流转：`In-progress` → `Ready to Release`。

已按 PLAN-21 完成 SKILL 与 README 修订并验证：ticket check 通过，loop-review 共享测试 17 项通过（1 项 skip），git diff --check 通过；准备提交。
