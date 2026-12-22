# PLAN-1 清理 0004 旧备份表：forward 迁移、升级说明与测试

- 制定时间：2026-12-22T22:56:32+08:00
- Git 基线：intergration/v0.2.0@3028b7（tree 08ad30）
- 工作区：未提交修改 3 项（HEAD tree 不包含）
- 替代计划：无

## 目标与依据

依据 VZS-1 工单与 v0.2.0 里程碑计划：清理 `videosub/migrations/0004_sync.sql` 留下的三张旧备份表 `_old_model_0004`、`_old_tr_0004`、`_old_tr_sec_0004`，移除升级留底数据，并补齐升级、恢复说明与验证。里程碑 PLAN-1 已明确做法为“新增 forward 迁移删除三张旧备份表、更新升级说明与数据库测试”。

现状（基线 `intergration/v0.2.0` @ `3028b77`，工作区干净）：

- `0004_sync.sql` 在重建 `model`、`tr`、`tr_sec` 前把旧表改名为 `_old_model_0004`、`_old_tr_0004`、`_old_tr_sec_0004` 留底；运行时业务代码没有任何读写这三张表的逻辑，引用仅在 `0004_sync.sql`、`videosub/tests/test_db.py`、`videosub/docs/upgrade.md` 与历史记录中。
- v0.1.0 tag 的迁移集实际为 `0000`–`0005`（含 `0005_model_file_times.py`），旧库升级后 `migrations` 账本 6 条，三张留底表仍在。`0004` 之外同名的 `_old_tr`、`_old_model`、`_old_line` 属 0001/0003 的历史表，已由 0003 清理，不在本单范围。
- `videosub/db/migrate.py` 按文件名顺序执行未记账迁移，每个文件一个事务，失败整体回滚且不记账；迁移全部通过后 `migrate.check` 才通过；`prepare` 与 `Store` 打开库时自动执行。
- `videosub/docs/upgrade.md` 仍写“v0.1.0 应包含 `0000` 到 `0004` 五个文件”“三张旧表都应存在”，且回滚段只提 0004，与 v0.1.0 实际已含 0005、以及 v0.2.0 将删除旧表不符。
- `videosub/tests/test_db.py` 有对三张旧表内容/列结构的断言，以及账本条数 6 的断言；新增迁移后这些断言需要分层调整。

本单只新增 forward 迁移、更新升级文档与测试；不改任何已发布迁移文件，不改迁移框架或运行时业务代码。

## 详细方案

### 1. 新增迁移 `videosub/migrations/0006_drop_0004_backups.sql`

按 `videosub/migrations/AGENTS.md` 命名规则新增 SQL 迁移，排在 `0005` 之后成为最后一份。内容只有三条语句，各占一行：

```sql
DROP TABLE IF EXISTS _old_model_0004;
DROP TABLE IF EXISTS _old_tr_0004;
DROP TABLE IF EXISTS _old_tr_sec_0004;
```

- 由 `migrate._apply` 包在单个事务中：三条 DROP 要么全部生效并记账，要么全部回滚且不记账；记账后再次打开不会重跑。
- 用 `IF EXISTS`：表已不在时视为目标已达成，不因某张留底表此前被手工删除而阻塞升级；与 `0003_import_legacy.py` 清理 `_old_*` 历史表的做法一致。
- 只删这三张表：不触碰 `line`、`tr`、`tr_sec`、`best`、`model`、`model_file`、`rev` 等业务表、任何索引与 `migrations` 账本原有行，也不删其他 `_old_*` 表。
- 不在迁移里执行 `VACUUM`、不重写整库：迁移运行在事务内，且 `VACUUM` 需要额外磁盘空间和停机；DROP 释放的页回到 SQLite 空闲页列表供后续复用，库文件大小不一定缩小。文档说明停程序后可自行 `VACUUM` 回收空间，这属于运维选项，不是本单验收项。

### 2. 更新 `videosub/docs/upgrade.md`

- 顶部提示：标明 v0.2.0 的 `0006_drop_0004_backups.sql` 会删除三张 0004 留底表，删除不可逆；升级前必须停止所有使用该库的程序，并按既有步骤用 SQLite `backup()` 备份整库；升级执行后无法靠改账本找回旧表。
- 升级前：说明从 v0.1.0 升到 v0.2.0 时 `--status` 会看到 `0006_drop_0004_backups.sql` 为未应用（pending）；如还需要旧表原始内容做对照，必须在升级前从升级前整库备份的副本查询或导出；升级后三张表不再存在。
- 升级后核对：迁移账本清单改为“v0.1.0 应包含 `0000` 到 `0005` 六个文件”（修正原文“到 0004 五个文件”）；执行 v0.2.0 迁移后应包含 `0000` 到 `0006` 七个文件且全部为已应用。旧表核对由“三张旧表都应存在”改为“都应不存在”，同一 `sqlite_master` 查询应返回空。
- `0004_sync.sql` 说明表：保留 0004 的合并行为描述，把“旧内容留在 `_old_*_0004`”注明为 0004/v0.1.0 阶段的行为、现已由 0006 删除；行数对照说明改为只能在升级前整库备份的副本上进行。
- 新增“`0006_drop_0004_backups.sql` 做了什么”小节（或表格行）：只删除 `_old_model_0004`、`_old_tr_0004`、`_old_tr_sec_0004` 三张表；业务表、索引与账本原有记录不变；旧表数据只能从升级前备份找回；库文件不一定变小，停程序后手动 `VACUUM` 是可选的回收手段。
- 回滚段：保留“停新版 → 移走当前 db/wal/shm → 复制升级前备份回 `cache/zhsub.db` → 清掉旧残留”的步骤；把“新版发现 0004 未记账会再次自动迁移”改为面向现状的表述：恢复备份后应使用与备份同代的旧代码（如 v0.1.0）启动；若用含 0006 的新代码启动，新代码会把恢复出来的、尚未记账的 0006 当作待执行迁移自动执行并再次删掉三张旧表。回滚只能整库恢复到备份时点，0006 不能靠删账本行单独回退，备份之后写入的数据会丢失。
- 不改 `CHANGELOG.md` 的 v0.1.0 历史条目；v0.2.0 条目按里程碑计划在版本发布时统一补。`videosub/docs/database.md` 不描述旧表，无需改。

### 3. 调整并新增 `videosub/tests/test_db.py` 测试

既有断言适配（迁移集由 6 个变为 7 个，完整迁移后三张旧表不再存在）：

- `MigrationLedger.test_fresh_db_and_no_rerun`：账本列表末尾加 `0006_drop_0004_backups.sql`。
- 两处 `migrations` 账本条数断言由 6 改为 7（`test_memory_persists...` 与 `MigrationLedgerRobustness.test_concurrent_first_open_of_legacy_db`）。
- `ModelIdAndSyncMigration.test_sync_migration_aligns_models_and_rebuilds_references` 与 `test_tr_sec_alias_collision_tie_keeps_smaller_rowid`：为了保留 0004 阶段对三张留底表行数、内容与列结构的断言，先在临时目录只复制 `0006` 之前的迁移文件（即 `0000`–`0005`，等同 v0.1.0 迁移集）执行升级并保留现有留底断言；再对同一连接用仓库完整迁移目录调用 `migrate.run(conn)`，断言只新应用 `0006_drop_0004_backups.sql`、三张旧表消失、业务表数据与索引仍与前述断言一致。

新增测试类（如 `Drop0004BackupTablesMigration`，只用临时目录与内存 SQLite，不触碰真实库）：

1. `test_upgrade_from_v010_drops_only_the_three_backup_tables`：构造只应用过 `0000`–`0005` 的 v0.1.0 形态库（迁移文件子集），写入 `model`、`line`、`tr`、`tr_sec`、`best`、`model_file`、`rev` 数据，并给三张 `_old_*_0004` 各插入若干行、另建一张无关表 `_old_other_0004`。随后在完整迁移目录下调用 `migrate.run(conn)`：只返回 `["0006_drop_0004_backups.sql"]`；三张目标表在 `sqlite_master` 中不存在；`_old_other_0004` 与全部业务表仍在，逐表 `SELECT *` 快照、索引集合、`migrations` 账本原有 6 行与 `sqlite_master` 中业务表定义均不变；账本共 7 条且 `migrate.check` 通过、`migrate.status` 无 pending；`PRAGMA integrity_check` 为 `ok`；再次调用 `migrate.run(conn)` 返回 `[]`。
2. `test_fresh_install_has_no_0004_backup_tables`：内存库执行完整迁移，返回列表以 `0006_drop_0004_backups.sql` 结尾且包含全部 7 个迁移，账本 7 条，三张旧表不在 `sqlite_master` 中，`migrate.check` 通过。
3. `test_failure_rolls_back_all_drops_and_ledger`：在 v0.1.0 形态库上用 `sqlite3.Connection.set_authorizer` 拒绝对 `_old_tr_sec_0004` 的 `SQLITE_DROP_TABLE` 操作，调用 `migrate.run(conn)` 抛 `SystemExit` 且信息含 `0006_drop_0004_backups.sql`；清除拦截后断言三张表仍全部存在且数据原样、账本没有 0006 记录（证明单事务回滚且不记账）；再调用 `migrate.run(conn)` 返回 `["0006_drop_0004_backups.sql"]` 且三表消失。
4. `test_rollback_restores_pre_upgrade_whole_db_backup`：在含业务数据与三张备份表数据的 v0.1.0 形态库上用 `sqlite3.Connection.backup()` 备份到独立文件；对原库跑完整迁移确认三表已删；把备份恢复为新的库文件后验证三张表与数据、原有 6 条账本仍在，`migrate.status` 显示 0006 为 pending，再跑迁移只会应用 0006 并再次删表，说明回滚依赖整库备份而非删账本行。

### 4. 范围边界

- 不修改 `0004_sync.sql`、`0005_model_file_times.py` 等已发布迁移文件（改内容会导致账本 sha 不一致），不改 `migrate.py`、`sqlite.py`、`cli/migrate.py` 与业务代码。
- 不新增 CLI 参数或运行时清理逻辑；不在迁移中做 `VACUUM`；不清理其他 `_old_*` 表与无关数据。
- 不对用户真实数据库执行迁移或回滚演练；全部验证使用内存库或临时目录。

## 实施步骤

1. 获准开始后，从最新的 `intergration/v0.2.0` 切出 feature 分支，建议名 `feature/vzs-1-drop-0004-backups`。
2. 新增 `videosub/migrations/0006_drop_0004_backups.sql`（三条 `DROP TABLE IF EXISTS`）。
3. 按方案更新 `videosub/docs/upgrade.md`。
4. 按方案调整 `videosub/tests/test_db.py` 既有断言并新增测试类与 4 个用例。
5. 验证（项目 Python 3.11，`.venv/bin/python`）：
   - `.venv/bin/python -m unittest videosub.tests.test_db videosub.tests.test_model_file_migration -v`
   - `.venv/bin/python -m unittest discover -s videosub/tests -v`（全套回归）
   - `.venv/bin/python -m compileall -q videosub cli .agents`
   - 用临时库文件跑 `cli/migrate.py` 的 `--status`、`--check`、应用与复查，确认无 0006 pending、三旧表不存在（不指向真实库）。
   - `.venv/bin/python .agents/skills/ticket/scripts/ticket.py check` 与 `.venv/bin/python .agents/skills/milestone/scripts/milestone.py check`。
6. 按分批规则停下汇报改动、测试结果与 diff 概况，提交信息经二次确认后再提交；不自动进入其他工单。

## 详细验收标准

- 存在 `videosub/migrations/0006_drop_0004_backups.sql`，命名符合迁移目录约束，内容只含删除三张旧备份表的 `DROP TABLE IF EXISTS` 语句，位于迁移序列末尾，且 `0004`/`0005` 等已发布迁移文件未被改动。
- 从 v0.1.0 形态库（已应用 `0000`–`0005`）升级后：只新应用 `0006_drop_0004_backups.sql`；`_old_model_0004`、`_old_tr_0004`、`_old_tr_sec_0004` 均不存在；其他业务表、无关表、索引、表定义、原有 6 条账本记录与全部业务数据不变；账本共 7 条且 `migrate.check` 通过；`PRAGMA integrity_check` 返回 `ok`；再次运行迁移不重复执行。
- 全新库直接迁移后账本 7 条、三张旧表不存在、`migrate.check` 通过。
- 迁移失败时三张表的删除与记账整体回滚：表与数据仍完整、账本无 0006；解除失败原因后重跑成功且三表消失。
- 回滚测试通过：用升级前整库备份恢复后三张旧表与数据仍在、账本显示 0006 pending，再迁移会重新应用 0006；测试与文档一致说明回滚不能只靠删账本行。
- `videosub/docs/upgrade.md` 不再残留“三张旧表都应存在”“v0.1.0 只含 0000 到 0004”等过期表述；已写明 0006 的删除行为、不可逆与升级前整库备份要求、旧数据对照只能在备份副本上进行、v0.1.0 六个/v0.2.0 七个迁移文件的核对清单、旧表查询应为空，以及回滚需恢复整库备份并用同代旧代码启动的边界。
- 新增 4 个用例与调整后的既有测试全部通过，`videosub/tests` 全套通过，`compileall` 通过，`ticket.py check` 与 `milestone.py check` 通过。
- 提交前 diff 仅包含本方案列出的文件（新迁移、`upgrade.md`、`test_db.py` 及必要的工单/计划文档），不包含对真实数据库或 `.venv` 等无关改动。

## 风险与恢复方式

- **不可逆删除**：0006 记账后三张旧表与其数据无法从当前库找回，只能依赖升级前整库备份；文档必须在升级前步骤就提示备份与可选导出。恢复方式是按 `upgrade.md` 回滚段恢复整库备份并停用残留 wal/shm 后，用同代旧代码启动。
- **误删同名表风险低**：表名带 `0004` 后缀且是迁移内部命名；`IF EXISTS` 会删除任何同名表，若用户曾自行建同名业务表会被删除，这一点在文档的 0006 说明中写明表名。
- **已有旧表被手工删除**：`IF EXISTS` 不阻塞升级，迁移后达到三表均不存在的目标状态。
- **删除大表耗时或锁冲突**：`BEGIN IMMEDIATE` 需写锁，可能等待其他连接释放；失败则整体回滚不记账。升级前要求停止所有使用该库的程序，测试不覆盖真实并发负载。
- **库文件不缩小**：DROP 只释放页，不收缩文件；如需回收空间，停程序后手动 `VACUUM`，属文档说明的运维操作，不在迁移中执行、不作为验收项。
- **测试脆弱点**：0004 既有测试若直接断言完整迁移后仍有旧表会失败，方案通过先跑 `0000`–`0005` 子集保留 0004 覆盖，再跑完整目录验证 0006；只使用临时/内存数据库与标准库 `sqlite3`，不触碰真实库。
- **回滚验证局限**：测试用 SQLite `backup()` 在临时文件间模拟恢复，不操作用户真实库；真实恢复步骤依赖文档与人工执行。

## 待确认事项

1. 迁移写法：推荐三条 `DROP TABLE IF EXISTS`（某张表已手工删除时视为已清理、不阻塞升级，与 0003 先例一致）；若希望任一旧表缺失即报错中断，可改为严格 `DROP TABLE`，请确认选择。
2. 是否接受“只删表、不在迁移中 `VACUUM`、不保证库文件缩小；需要缩容则停程序后另行手动执行”。
3. 是否接受删除不可逆、旧表内容只能靠升级前整库备份找回，并据此写升级与回滚说明。
4. 请确认本计划（可提出调整）。确认计划不等于批准执行；确认后仍需你明确指示开始，我才会切分支并按方案实现。VZS-1 将设目标版本 v0.2.0、状态置为 Ready to Dev。
