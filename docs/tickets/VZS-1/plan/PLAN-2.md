# PLAN-2 升级文档改为通用流程，移除 0004/0006 版本细节

- 制定时间：2026-12-22T23:06:16+08:00
- Git 基线：feature/vzs-1-drop-0004-backups@3028b7（tree 08ad30）
- 工作区：未提交修改 7 项（HEAD tree 不包含）
- 替代计划：[PLAN-1](PLAN-1.md)

## 目标与依据

VZS-1 的目标仍是清理 `videosub/migrations/0004_sync.sql` 留下的三张旧备份表，并让升级文档保持准确。用户审阅 PLAN-1 的实现时指出：升级文档不应逐版描述哪份迁移新增或删除了哪些备份表，否则以后每加一次、每删一次留底都要改升级文档。这个原则与 `.agents/docs/rules/docs/docs-describe-behavior.md` 一致：文档只写职责、行为与必要限制，版本特有的迁移过程不应沉淀为常驻说明。

现状：当前在 `feature/vzs-1-drop-0004-backups` 分支，基于 `intergration/v0.2.0@3028b77`，工作区有未提交改动。PLAN-1 的迁移与测试部分已经实现并验证：新增 `0006_drop_0004_backups.sql`、调整并新增 `test_db.py` 用例，定向 72/72、全套 280/280 通过。PLAN-1 的文档部分在工作区把 `0004` 留底、`0006` 删表、各版本账本文件数量、旧表存在性核对、备份文件名示例等版本细节写进了 `videosub/docs/upgrade.md`；这使升级文档与具体迁移绑定，是本次要撤销并重新设计的部分。

PLAN-2 替代 PLAN-1，保留已实现的迁移与测试方案，重写升级文档部分：把 `videosub/docs/upgrade.md` 收敛为与版本无关的通用升级与恢复操作指南；版本特有的迁移内容归迁移文件自身、运行时 `--status` / `--check` 输出以及发布时的版本 CHANGELOG，不再写进升级文档。本计划只改文档与一处迁移注释，不改运行时行为。

## 详细方案

### 1. 明确文档职责，停止逐版维护升级指南

- `videosub/docs/upgrade.md` 只回答稳定问题：迁移怎么运行、升级前怎么停程序/看状态/备份、怎么执行、升级后怎么通用核对、失败或回滚怎么恢复。只写这些通用的职责、行为与必要限制。
- 不写入任何单个版本特有的内容：不列某份迁移改了什么表、合并多少行、留下或删除了哪些旧表，不列某版本应有的迁移文件个数，不写某版本旧表“应存在/应为空”，不把备份示例文件名绑定到某个版本号，也不出现具体版本号（如 v0.1.0、v0.2.0）或迁移编号（如 0004、0006）或旧表名。
- 版本特有内容的归属：迁移文件自己的注释与 SQL 说明本次结构/数据变化（`0006_drop_0004_backups.sql` 注释已写明删除的三张旧表与不可逆）；`python cli/migrate.py --status` / `--check` 运行时列出实际待执行或已应用的文件名；根目录 `CHANGELOG.md` 在发布该版本时记录用户可见变化与升级注意（v0.2.0 条目按里程碑计划在版本发布时统一整理，本单不改 CHANGELOG；已发布的 v0.1.0 条目不改）。
- 这样以后任意迁移新增或删除旧备份表，只需要迁移文件与对应版本的 CHANGELOG，不需要改 `upgrade.md`。

### 2. 重写 `videosub/docs/upgrade.md`

保留标题、顶部返回链接行与 `## 迁移怎么运行` 的通用机制说明；逐节调整如下：

- 开头提示改为通用版：程序不会自动备份；迁移可能重建表、合并或删除数据（包括旧备份表），执行过的步骤不能单独撤销；每次升级前都要停掉所有使用该库的任务并保存整库备份；升级失败或退回旧版时，依据是升级前的整库备份和与备份同代的旧代码，不是删改迁移账本。删除现行第 7 行关于 v0.1.0 的 0004、v0.2.0 的 0006 与三张表名的整段。
- `## 迁移怎么运行`：保持现有通用说明不变（主管线 `db_file.prepare()` 与 `Store` 打开库时自动迁移、`migrations` 账本与 SHA-256、每个文件一个事务且整次升级不是一个大事务、不改账本和已发布迁移、只以新增迁移演进、`--status`/`--check` 只读、`migrate.py` 才执行）。
- `## 升级前：停程序、看状态、备份`：
  - 保留四步通用流程：停掉所有使用该库的任务；用新代码只读运行 `--status`；用 SQLite `backup()` API 做整库备份并说明不要复用/覆盖旧备份及 WAL 原因；对备份跑 `PRAGMA integrity_check` 返回 `ok`。
  - 删除第 32 行“从 v0.1.0 升到 v0.2.0 时 `--status` 会额外列出 `0006...` 为 pending，只删除 0004 留下的三张旧表……”整段，替换为通用提示：`--status` 只列出待执行的文件名；迁移可能重建、合并或删除旧数据与旧备份表，如还需要旧结构或旧数据做对照，只能在升级前从整库备份的副本查询或导出；不确定先在备份副本上演练。
  - 备份示例与完整性检查示例中的文件名从 `zhsub-before-v0.2.0.db` 改为通用的 `zhsub-before-upgrade.db`；说明文字去掉“以升级到 v0.2.0 为例”，改为每次升级改成带日期或目标版本的新文件名。
- `## 执行升级`：保持现有通用说明不变（先单独 `python cli/migrate.py`，看到逐个 `[迁移]` 与成功结语、退出码 0，再启动 `zhsub.py`；失败时主流程停止）。
- `## 升级后核对`：只保留通用核对：
  - 再跑 `python cli/migrate.py --check`，应全部 `applied`、无 `pending` / `changed` / `missing`、退出码 0。
  - 可只读执行 `PRAGMA integrity_check` 返回 `ok`；可只读比对 `SELECT name FROM migrations ORDER BY name;` 与所用代码 `videosub/migrations/` 目录里的迁移文件名集合一致（含 `0000_migrations.sql`）；不要手改账本。
  - 加一句稳定指引：各版本迁移具体改了什么、旧表或旧数据何时清理，以 `videosub/migrations/` 下对应迁移文件及根目录 `CHANGELOG.md` 的版本说明为准；本文只维护通用升级与恢复流程。不写任何具体迁移编号或版本号。
  - 删除现行第 67–68 行的版本账本文件个数与三张旧表存在/为空核对；删除第 69 行针对 0004 后结构的 `PRAGMA table_info(tr)` 与模型 id 长度 SQL；删除第 71–81 行整个 `0004_sync.sql` 行为表、旧表行数对照说明；删除第 83–88 行整个 `0006_drop_0004_backups.sql` 小节（其不可逆、单事务、不执行 VACUUM 等通用限制由开头提示、`迁移怎么运行` 与回滚段承接，不再与具体文件绑定）。
- `## 本机模型状态升级`（现行第 90–110 行）：从 `upgrade.md` 整体移出。该节同样是面向某次迁移的版本特有说明；模型状态五态、自动候选仅取 `ok`、旧行时间字段近似回填、既有 `ok` 保留、体检覆盖范围等长期行为已在 `videosub/docs/models.md` 的模型表字段与“本机状态与体检”小节、`videosub/docs/engines.md` 的“引擎体检”小节完整说明，`upgrade.md` 不必重复维护。本计划不修改 `models.md`，也不将该节搬进别的文档。
- `## 升级失败或需要回滚`：保留三步通用恢复：停新版并保留现场；清理 `-wal` / `-shm` 残留后把升级前备份复制回 `cache/zhsub.db`；用与备份同代的旧代码启动确认。第 3 步去掉 0006/0004 具体编号，改为通用警告：不要用含更新迁移的新版代码打开恢复出来的旧备份，它会把备份中尚未记账的后续迁移当作待执行并自动执行，可能再次重建或删除刚恢复的表和数据。结尾保留通用限制：恢复到备份时点，备份后新数据不在备份里；破坏性迁移只能靠升级前整库备份找回，不能靠删账本行单独回退；迁移中途失败不确定哪些已提交时整库恢复最稳妥。
- 目标文档中不再出现 `0004`、`0006`、`_old_`、`v0.1.0`、`v0.2.0`、固定迁移文件个数等版本绑定内容，只使用“旧版/新版/目标版本/同代旧代码”等通用表述。

### 3. 处理关联链接与迁移注释

- `videosub/docs/engines.md` 末尾附近现有“状态与升级影响见 [模型清单](models.md#本机状态与体检)和 [升级说明](upgrade.md#本机模型状态升级)”。移出该节后此锚点失效，改为只保留 `[模型清单](models.md#本机状态与体检)` 链接并同步调整措辞（例如“状态与升级影响见 [模型清单](models.md#本机状态与体检)。”）；修改前在仓库内检索所有指向 `upgrade.md#本机模型状态升级` 或相关标题的引用，全部处理。
- `videosub/migrations/0006_drop_0004_backups.sql` 第 2 行注释中的说明路径 `docs/upgrade.md` 与实际位置不符，改为 `videosub/docs/upgrade.md`；三条 `DROP TABLE IF EXISTS` 语句保持不变。该迁移尚未提交、未发布，任何已发布账本都不依赖其旧指纹。
- `CHANGELOG.md`、`videosub/docs/database.md`、`videosub/docs/models.md` 不改。

### 4. 明确保持不变的部分（沿用 PLAN-1，已实现并验证）

- `videosub/migrations/0006_drop_0004_backups.sql` 仍只删除 `_old_model_0004`、`_old_tr_0004`、`_old_tr_sec_0004` 三张 0004 留底表，不删其他 `_old_*` 或业务表，不 `VACUUM`。
- `videosub/tests/test_db.py` 保留 PLAN-1 的全部调整与新增 4 个用例（v0.1.0 形态库升级只删三表、全新库、失败整体回滚不记账、恢复升级前整库备份后重新应用 0006），不改测试断言或行为。
- 不改 `0004_sync.sql`、`0005_model_file_times.py` 等已发布迁移，不改 `migrate.py`、`sqlite.py`、`cli/migrate.py` 与业务代码。

### 5. 最终文件范围

- 相对当前工作区继续修改：`videosub/docs/upgrade.md`（按本计划重写，覆盖 PLAN-1 引入的版本细节）、`videosub/docs/engines.md`（一处链接）、`videosub/migrations/0006_drop_0004_backups.sql`（仅注释路径）。
- 保持 PLAN-1 已改但不回退：`videosub/tests/test_db.py` 与新建 `videosub/migrations/0006_drop_0004_backups.sql` 的三条 DROP。
- CLI 自动维护：新增 `docs/tickets/VZS-1/plan/PLAN-2.md`，`docs/tickets/VZS-1/TICKET.md` 的当前计划改指 PLAN-2 并追加评论，`docs/tickets/README.md` 等由 CLI 按需刷新；`PLAN-1.md` 保留为历史。工单状态维持 `In-progress`，不执行任何 git add / commit / push / reset。

## 实施步骤

1. 待用户确认 PLAN-2 并明确给出开始指令后，在当前 `feature/vzs-1-drop-0004-backups` 分支的现有未提交改动上继续；不重置、不暂存、不丢弃已实现的迁移与测试。
2. 按方案第 2 节重写 `videosub/docs/upgrade.md`，保留通用流程与链接，删除全部版本特有内容。
3. 按方案第 3 节更新 `videosub/docs/engines.md` 的引用，修正 `0006_drop_0004_backups.sql` 注释路径。
4. 验证：
   - 对 `videosub/docs/upgrade.md` 搜索 `0004|0006|_old_|v0\.1\.0|v0\.2\.0` 应无匹配，人工确认无固定文件数量、无旧表名、无失效锚点；确认通用流程各节仍在且备份示例两处文件名一致。
   - 在仓库内搜索 `upgrade.md#本机模型状态升级` 应无匹配；检查 `videosub/docs/engines.md` 的 `models.md#本机状态与体检` 锚点存在。
   - `.venv/bin/python -m unittest videosub.tests.test_db videosub.tests.test_model_file_migration`（预期 72/72）。
   - `.venv/bin/python -m unittest discover -s videosub/tests`（预期 280/280）。
   - `.venv/bin/python -m compileall -q videosub cli .agents`。
   - `.venv/bin/python .agents/skills/ticket/scripts/ticket.py check` 与 `.venv/bin/python .agents/skills/milestone/scripts/milestone.py check`。
5. 停下汇报文档改动概况、验证结果与完整 diff 范围，提出提交信息等待二次确认；不自行暂存或提交，不进入其他工单。

## 详细验收标准

- `videosub/docs/upgrade.md` 是与版本无关的通用升级与恢复指南：不包含 `0004`、`0006`、`_old_`、`v0.1.0`、`v0.2.0` 及固定迁移文件个数、旧表名、`0004_sync.sql` 行为表、`0006_drop_0004_backups.sql` 小节、版本化的备份文件名；未来迁移新增或删除旧备份表时不需要修改该文档。
- 通用安全信息不丢失：开头说明程序不自动备份、迁移可能重建/合并/删除数据且旧备份表删除不可逆、失败或回退依赖升级前整库备份与同代旧代码；升级前四步（停程序、`--status` 只读、`backup()` API 整库备份及通用文件名示例、`integrity_check` 返回 `ok`）完整；`迁移怎么运行` 的账本/单文件事务/只增不改迁移规则完整；执行升级的 `python cli/migrate.py` 与成功输出说明完整；升级后只保留 `--check` 全 `applied` 等通用核对并指向迁移文件与 `CHANGELOG.md`；回滚三步与“不要用新版代码打开恢复的旧备份自动重跑未记账迁移”的警告完整，且不再提 0006/0004 具体编号。
- `videosub/docs/upgrade.md` 中不再有“本机模型状态升级”小节；`videosub/docs/engines.md` 不再链接该锚点，改为仅指向仍存在且内容覆盖相应行为的 `models.md#本机状态与体检`；仓库内无指向 `upgrade.md#本机模型状态升级` 的残留引用。
- `videosub/migrations/0006_drop_0004_backups.sql` 仍只有三条 `DROP TABLE IF EXISTS` 删除三张旧表，仅第 2 行注释路径更新；PLAN-1 的测试改动与 4 个新用例保持并通过。
- 定向测试 72/72、全套 280/280、`compileall`、`ticket.py check`、`milestone.py check` 全部通过；`CHANGELOG.md` 与已发布迁移文件无改动；`git status` 仅显示本计划列出的文件范围（含工单/计划文档）。

## 风险与恢复方式

- **信息可见性下降**：删去 0006 的具体警告后，只读 `upgrade.md` 的用户不会再看到“本版会删哪三张表”。缓解：通用开头与升级前提示明确迁移可能重建、合并或删除旧数据与旧备份表且不可逆，要求升级前备份并可在备份副本演练；`--status` 会列出待执行的 `0006_drop_0004_backups.sql`；迁移文件注释写明删除目标与不可逆；v0.2.0 发布时在 CHANGELOG 条目记录这项用户可见变化（按里程碑计划由发布收尾统一写）。
- **移出“本机模型状态升级”造成信息缺口或死链**：已核对 `videosub/docs/models.md` 的模型表字段、“本机状态与体检”小节及 `videosub/docs/engines.md` 的“引擎体检”小节已覆盖五态、候选仅取 `ok`、旧行时间字段近似回填、既有 `ok` 保留与体检范围；只需修正 `engines.md` 的链接并通过仓库检索确认无其他引用。
- **误伤现有未提交实现**：当前工作区同时有 PLAN-1 的迁移与测试改动，本计划只重写文档、改注释路径与链接，不执行重置、清理或覆盖测试文件；PLAN-1 作为历史计划保留，必要时可通过 `git diff` 对照。
- **迁移注释变更影响指纹**：0006 尚未提交、未发布，没有任何已发布账本记录它的 SHA-256；测试均基于临时或内存库新建迁移集，重跑测试即可验证。如希望零改动迁移文件，也可只保留原注释，不影响文档验收。
- **回退方式**：本次只改文档与注释，不改运行时行为；文档问题可通过再次修订或从 git 历史恢复对应文件修正，不涉及数据恢复；不在本计划中执行任何 git 写操作。

## 待确认事项

1. 是否同意 `videosub/docs/upgrade.md` 完全与版本无关：删除原有的 `0004_sync.sql` 行为表、按版本列迁移文件数与旧表存在性的核对、本次 PLAN-1 新增的 0006 小节，以及所有版本号与旧表名；备份示例改用通用文件名 `zhsub-before-upgrade.db`；版本特有说明只留在迁移文件、运行时检查输出与发布时的 CHANGELOG。推荐：全部归位，之后不再因迁移增删旧备份表改升级文档。
2. 原有的“本机模型状态升级”小节同属版本特有迁移说明，是否同意一并从 `upgrade.md` 移出（长期行为已在 `models.md` / `engines.md`，只同步修正 `engines.md` 的链接；v0.2.0 的升级影响随版本 `CHANGELOG.md` 条目记录）？推荐移出；若你希望保留该节，则仍删净 0004/0006 等迁移与旧表细节。
3. 确认计划不等于批准执行：确认后仍需你明确说开始，我再按 PLAN-2 修改文档并重跑验证；已实现的 0006 迁移主体与测试保持不变。
