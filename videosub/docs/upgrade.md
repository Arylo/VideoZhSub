# 升级与恢复本地数据库

> [← 返回 README](../../README.md) · [数据库结构](database.md) · [配置与数据目录](config.md) · [排错与已知限制](troubleshooting.md)

已有旧库、换到带新迁移的代码时需要看这里。全新安装不用手工升级：首次启动会按正常流程建库、跑完迁移。

**程序不会自动备份。** v0.1.0 的 `0004_sync.sql` 会重建 `model`、`tr`、`tr_sec` 三张表；如果升级失败或需要退回旧版，依据是升级前保存的整个库文件，不是删掉某条迁移记录。

## 迁移怎么运行

主管线在准备阶段、处理视频前调用 `db_file.prepare()`：连接 `<ZHSUB_HOME>/cache/zhsub.db`，按文件名顺序执行 `videosub/migrations/` 里还没有记账的迁移，最后核对账本。`Store` 打开库时也会走同一套迁移，但主管线不会依赖这个兜底：迁移没成功就不开始处理视频。

- 账本在同一个库的 `migrations` 表，记录每个已执行文件及 SHA-256。执行过的迁移改了内容会报 `changed`，文件不在会报 `missing`，二者都不重跑。
- 每个迁移文件是一个事务：当前文件失败就整体回滚、不记账，下次可以重跑。**整次升级不是一个大事务**，故障前已经成功的文件仍会留在账本里。
- 不要删改 `migrations` 里的记录或已执行过的迁移文件来尝试回退/重试。回退用整库备份；修好代码后重跑迁移会从账本接着走。
- 新表结构与回填规则只通过**新增迁移**加入；不得回头修改已发布的旧迁移。

`python cli/migrate.py --status` 和 `--check` 只读，不建库、不改库；不带参数的 `python cli/migrate.py` 才会执行迁移。正常启动主流程同样会自动执行。

## 升级前：停程序、看状态、备份

1. 结束所有正在使用这个库的任务：正在跑的视频、同步和其他同时运行的 CLI 都要退出。先不要启动新版程序，直到备份完成。

2. 用准备升级到的新代码，只读查看待执行的迁移：

   ```bat
   python cli/migrate.py --status
   ```

   尚未执行的显示 `pending`，已跑过的显示 `applied`。这一步不会改库；如果直接运行 `python cli/migrate.py`（没有 `--status`），它就会开始执行迁移。

3. 建好备份目录 `<ZHSUB_HOME>/backups/`，用 SQLite 备份 API 从旧库做一份完整备份。下面只是示例，把占位路径换成实际路径，并给备份一个带日期的新文件名：

   ```bat
   python -c "import sqlite3; s=sqlite3.connect(r'<ZHSUB_HOME>/cache/zhsub.db'); d=sqlite3.connect(r'<ZHSUB_HOME>/backups/zhsub-before-v0.1.0.db'); s.backup(d); d.close(); s.close()"
   ```

   用 `backup()` 而不是在程序还开着时直接复制 `zhsub.db`：WAL 模式下最新提交可能还在 `zhsub.db-wal` 里，备份 API 会生成一份一致、自包含的库文件。升级前不要复用或覆盖上一份可用的备份。

4. 检查备份能读且完整；返回 `ok` 才算可用：

   ```bat
   python -c "import sqlite3; c=sqlite3.connect(r'<ZHSUB_HOME>/backups/zhsub-before-v0.1.0.db'); print(c.execute('PRAGMA integrity_check').fetchone()[0]); c.close()"
   ```

## 执行升级

先单独执行迁移（它和正常启动时主流程调用的是同一套迁移代码）：

```bat
python cli/migrate.py
```

看到逐个 `[迁移] ...` 和最后的 `迁移已全部执行，账本核对通过。`、退出码 0，就算迁移正常完成。之后再照常启动 `zhsub.py`。如果迁移失败，主流程会停止，不会带着半成品结构继续处理视频；先看报错，再决定修复后重跑还是按下文恢复备份。

## 升级后核对

- 再跑一次只读检查，应全部是 `applied`、没有 `pending` / `changed` / `missing`，退出码 0：

  ```bat
  python cli/migrate.py --check
  ```

- 用 SQLite 客户端（或任意能执行 SQL 的工具）只读查看：
  - `SELECT name FROM migrations ORDER BY name;`：v0.1.0 应包含 `0000` 到 `0004` 五个文件。
  - `SELECT name FROM sqlite_master WHERE type='table' AND name IN ('_old_model_0004', '_old_tr_0004', '_old_tr_sec_0004') ORDER BY name;`：三张旧表都应存在。
  - `PRAGMA table_info(tr);`：`line_id`、`model_id` 是复合主键；`SELECT id, name FROM model WHERE id IS NULL OR length(id) <> 26;` 应为空。

`0004_sync.sql` 做了什么、怎样算正常：

| 表 | 变化与预期 |
|---|---|
| `line` | 增加 `rev`，行数不变 |
| `model` | 用旧 `model` 映射重建，`id` 变成规范 ULID；旧内容留在 `_old_model_0004` |
| `tr` | 改为主键 `(line_id, model_id)`，按模型 id 映射并合并同键多条；旧内容留在 `_old_tr_0004`，**新表行数可以更少**（同键择优合并或没有可用 model_id 的旧行未导入） |
| `tr_sec` | 旧模型引用改写为新 `model.id`，按映射后的身份去重（保留 `updated_at` 最新、同一时间 `rowid` 小的一行），补 `created_at`（= `updated_at`）；旧内容留在 `_old_tr_sec_0004`，**新表行数可以更少** |
| `best` | 把旧模型引用改写为新 `model.id`，行数不变；增加 `rev` |

因此 `SELECT count(*) FROM tr` 或 `tr_sec` 和旧表不相等本身不是失败；要对照的是 `_old_tr_0004` / `_old_tr_sec_0004` 里的内容与各自合并规则。不放心就先在备份副本上演练，不要直接试在唯一一份真实库上。

## 本机模型状态升级

本机 `model_file.status` 扩为 `pending` / `error` / `ok` / `missing` / `disabled`。
**自动候选仅取 `ok` 且路径非空的模型**：升级后 `pending` / `error` 不会参与标准、快速或清洗候选，
即便磁盘上已有文件。既有且文件未变的 `ok` 保留，不强制全量重检；新增模型有文件时从 `pending` 开始，须体检。

- `db sync` 只扫描，不会仅凭文件存在把 `pending` / `error` 改成 `ok`。
- 路径/大小变化，或 `missing` 重新找到文件时回 `pending`；停用解除也只能回 `pending`，不能直接 `ok`。
- 体检结果更新 `model_file`：通过记 `ok`；缺文件记 `missing`，其它失败记 `error`，立即报错退出 `1`。
- 当前 `check_engines.py` **只测 GGUF 翻译模型，NLLB 被跳过**，ASR / 对齐 / VAD / 评分等其它角色不在覆盖内。
  新装这些角色的 `pending` 尚不能靠此命令升为 `ok`；不能把角色覆盖检查当作加载体检，也不要批量直接改 `ok` 绕过门槛。
  **NLLB 新增或文件变化后会留在 `pending`，排除于自动翻译候选**，本命令不能解除。
  非翻译角色的现有选择与 `require_roles()` 仍检查 catalog 和文件解析，尚未统一受 DB `status=ok` 门禁控制。
  当前没有本机停用/解除 CLI。

新增迁移还给 `model_file` 补 `created_at` / `updated_at`（均为 Unix 秒）：
首次建行后 `created_at` 不变；`status` / `path` / `bytes` / `is_fast` 实际变化才刷新 `updated_at`；
`synced_at` 仍只表示最近磁盘扫描。旧行由原 `synced_at` 近似回填两列，**不代表真实首次创建时间**。
升级后可用 `PRAGMA table_info(model_file);` 与
`SELECT name, status, created_at, updated_at, synced_at FROM model_file;` 只读核对。
五态及体检范围见 [模型清单](models.md#本机状态与体检)与 [引擎体检](engines.md#引擎体检)。

## 升级失败或需要回滚

1. 停掉新版程序。若还能保存现场，先把当前 `zhsub.db`、`zhsub.db-wal`、`zhsub.db-shm`（存在才要）移到别处留查，不要直接删掉。
2. 确保 `<ZHSUB_HOME>/cache/zhsub.db` 旁边没有旧的 `-wal` / `-shm` 残留，把升级前那份备份复制回去，作为新的 `cache/zhsub.db`。只替换主库文件却留着旧 WAL，可能把损坏状态带回来。
3. 用与备份同一代的旧代码启动并确认可用。**不要改用新版代码**；它发现 0004 未记账会再次自动迁移。

恢复到的就是做备份的那一刻：备份后新产生的译文、模型状态、同步进度都不在备份里。若迁移中途失败、无法确定哪些表已经提交，最稳妥的做法也是整库恢复，而不是手改 SQLite 结构或删账本行。

## `_old_*` 表什么时候清理

v0.1.0 **保留** `_old_model_0004`、`_old_tr_0004` 和 `_old_tr_sec_0004` 作为升级留底，不参与同步；不要手工 `DROP`，也不要为了清理再跑一次 0004。它们等到 v0.2.0 再按 [v0.2.0 计划](../../docs/plan/v0.2.0.md)处理。当前没有自动清理迁移。
